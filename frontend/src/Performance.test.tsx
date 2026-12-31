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
import { IndoorPace } from "@/IndoorPace";
import { parseFinish } from "@/performanceFormat";
import { SpeedLadder } from "@/SpeedLadder";

const id = "17ab130b-9010-4fd0-a3f4-2a6faac18087";
const activity = "6d2ff603-fa84-48be-a912-4b6ba96321e9";
const race = {
	result_id: id,
	revision: 1,
	saved_at: "2026-04-04T10:00:00Z",
	event_day: "2026-04-04",
	event_name: "Spring 5k",
	kind: "race",
	distance_mm: 5_000_000,
	finish_ms: 1_170_125,
	timing: "chip",
	other_official_ms: 1_185_000,
	activity_id: activity,
	reference: null,
	conditions: null,
	notes: null,
};

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

function change(label: string, value: string) {
	fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

test("records the submitted official time independently from the linked recording", async () => {
	history.replaceState(
		null,
		"",
		`/performance?activity=${activity}&date=2026-04-04`,
	);
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (_url, init) => {
			if (init?.method === "PUT") return Response.json(race);
			return Response.json({ items: [], truncated: false });
		});
	render(<App />);
	await screen.findByText("No results recorded yet");
	expect(
		screen.getByRole("link", { name: "Linked recording" }).getAttribute("href"),
	).toBe(`/activities/${activity}`);
	change("Event name", "Spring 5k");
	change("Distance", "5000");
	change("Finish time", "19:30.125");
	change("Timing basis", "chip");
	change("Gun time (optional)", "19:45");
	fireEvent.click(screen.getByRole("button", { name: "Save result" }));
	const result = await screen.findByRole("article");
	expect(within(result).getByText(/Chip time · Athlete-entered/)).toBeDefined();
	expect(within(result).getByText("Gun time · 0:19:45")).toBeDefined();
	const saved = fetch.mock.calls.find(([_url, init]) => init?.method === "PUT");
	expect(JSON.parse(String(saved?.[1]?.body))).toMatchObject({
		expected_revision: 0,
		event_day: "2026-04-04",
		activity_id: activity,
		distance_mm: 5_000_000,
		finish_ms: 1_170_125,
		other_official_ms: 1_185_000,
	});
});

test("keeps a stale edit draft and lets the athlete load the newer revision", async () => {
	history.replaceState(null, "", "/performance");
	vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
		if (init?.method === "PUT")
			return Response.json(
				{
					detail: "result_conflict",
					current: { ...race, revision: 2, event_name: "Corrected race" },
				},
				{ status: 409 },
			);
		return Response.json({ items: [race], truncated: false });
	});
	render(<App />);
	fireEvent.click(
		await screen.findByRole("button", { name: "Edit Spring 5k" }),
	);
	change("Event name", "My draft");
	fireEvent.click(screen.getByRole("button", { name: "Save result" }));
	expect((await screen.findByRole("alert")).textContent).toMatch(
		/draft has been kept/,
	);
	expect((screen.getByLabelText("Event name") as HTMLInputElement).value).toBe(
		"My draft",
	);
	fireEvent.click(screen.getByRole("button", { name: "Load latest revision" }));
	expect((screen.getByLabelText("Event name") as HTMLInputElement).value).toBe(
		"Corrected race",
	);
});

test("shows independent actual, reference and goal values and explains missing gaps", async () => {
	history.replaceState(null, "", "/performance");
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (_url, init) => {
			if (init?.method === "POST")
				return Response.json({
					version: "riegel-fixed-v1",
					exponent: 1.06,
					anchor: race,
					actuals: [race],
					target: { distance_mm: 42195000, finish_ms: 10800000 },
					rows: [3000, 5000].map((distance) => ({
						distance_m: distance,
						actual_s: distance === 5000 ? 1170.125 : null,
						reference_s: distance === 5000 ? 1170.125 : 680.84,
						target_s: distance === 5000 ? 1126.0438666 : 655.2328,
						actual_pace: distance === 5000 ? 234.025 : null,
						target_pace: 225.20877332,
						deficit: distance === 5000 ? 8.81622668 : null,
						actual_gap: null,
						target_gap: null,
						gap_difference: null,
					})),
				});
			return Response.json({
				items: [
					race,
					{
						...race,
						result_id: activity,
						event_name: "Unknown race",
						timing: "unknown",
					},
				],
				truncated: false,
			});
		});
	render(<App />);
	await screen.findByRole("button", { name: "Edit Spring 5k" });
	expect(
		within(screen.getByLabelText("Reference anchor")).queryByText(
			/Unknown race/,
		),
	).toBeNull();
	change("Reference anchor", id);
	change("Actual 5 km", id);
	change("Goal distance", "42195");
	change("Goal time", "3:00:00");
	fireEvent.click(screen.getByRole("button", { name: "Calculate comparison" }));
	const table = await screen.findByRole("table", {
		name: "Finish times and paces",
	});
	expect(
		within(table).getByRole("columnheader", { name: "Reference equivalent" }),
	).toBeDefined();
	expect(
		within(table).getByRole("columnheader", { name: "Goal pace (sec/km)" }),
	).toBeDefined();
	const row = within(table).getByRole("row", { name: /^5 km/ });
	expect(within(row).getByText("0:18:46")).toBeDefined();
	expect(within(row).getByText("+8.82")).toBeDefined();
	const gaps = screen.getByRole("table", {
		name: "Adjacent pace gaps (sec/km)",
	});
	expect(within(gaps).getByText("Need both results")).toBeDefined();
	expect(within(gaps).getAllByText("—")).toHaveLength(2);
	const comparison = fetch.mock.calls.find(
		([_url, init]) => init?.method === "POST",
	);
	expect(JSON.parse(String(comparison?.[1]?.body))).toEqual({
		anchor_id: id,
		actual_ids: [id],
		target: { distance_mm: 42195000, finish_ms: 10800000 },
	});
});

test.each([
	["19:30.125", 1170125],
	["180:00", 10800000],
	["168:00:00", 604800000],
	["168:00:00.001", null],
	["1:60:00", null],
	["00:60", null],
	["00:00", null],
	["1:0:00.0001", null],
	["time", null],
	["0:00:00:01", null],
])("parses finish time %s", (input, expected) =>
	expect(parseFinish(input)).toBe(expected),
);

test("retries the result list and shows distinct snapshots in paged history", async () => {
	history.replaceState(null, "", "/performance");
	const newer = { ...race, revision: 2, event_name: "Corrected 5k" };
	let attempts = 0;
	vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
		const path = String(url);
		if (path.endsWith("/history?before=2"))
			return Response.json({ items: [race], next_before: null });
		if (path.endsWith("/history"))
			return Response.json({ items: [newer], next_before: 2 });
		attempts += 1;
		return attempts === 1
			? Response.json({ detail: "unavailable" }, { status: 503 })
			: Response.json({ items: [newer], truncated: false });
	});
	render(<App />);
	fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
	fireEvent.click(
		await screen.findByRole("button", { name: "History for Corrected 5k" }),
	);
	fireEvent.click(
		await screen.findByRole("button", { name: "Older revisions" }),
	);
	expect(await screen.findByText(/Revision 1 · Spring 5k/)).toBeDefined();
	fireEvent.click(screen.getByRole("button", { name: "Latest revisions" }));
	expect(await screen.findByText(/Revision 2 · Corrected 5k/)).toBeDefined();
});

test.each([
	[404, "Not Found", /Restart Metron from the current checkout/],
	[503, "migration_required", /Upgrade the local store to schema v18/],
	[
		503,
		"performance_storage_unavailable",
		/Check that the local API and database/,
	],
])(
	"explains load failure %s (%s) without showing the empty state",
	async (status, detail, guidance) => {
		history.replaceState(null, "", "/performance");
		vi.spyOn(globalThis, "fetch")
			.mockImplementationOnce(async () => Response.json({ detail }, { status }))
			.mockImplementationOnce(async () =>
				Response.json({ items: [], truncated: false }),
			);
		render(<App />);
		const feedback = await screen.findByRole("alert");
		expect(feedback.textContent).toMatch(guidance);
		expect(screen.queryByText("No results recorded yet")).toBeNull();
		fireEvent.click(screen.getByRole("button", { name: "Retry" }));
		await screen.findByText("No results recorded yet");
		expect(screen.queryByRole("alert")).toBeNull();
	},
);

test("keeps a rounded half marathon eligible as an anchor and shows how to match the actual ladder", async () => {
	history.replaceState(null, "", "/performance");
	const rounded = {
		...race,
		event_name: "Half marathon",
		distance_mm: 21100000,
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
		if (init?.method === "PUT") {
			const { distance_mm } = JSON.parse(String(init.body));
			return Response.json({ ...rounded, distance_mm, revision: 2 });
		}
		return Response.json({ items: [rounded], truncated: false });
	});
	render(<App />);
	await screen.findByText(/Custom distance · eligible as a reference anchor/);
	const anchor = screen.getByRole("combobox", { name: "Reference anchor" });
	const actual = screen.getByRole("combobox", { name: "Actual 21.0975 km" });
	expect(
		within(anchor).getByRole("option", { name: /Half marathon/ }),
	).toBeDefined();
	expect(
		within(actual).queryByRole("option", { name: /Half marathon/ }),
	).toBeNull();
	fireEvent.click(screen.getByRole("button", { name: "Edit Half marathon" }));
	const distance = screen.getByRole("combobox", {
		name: "Distance",
	}) as HTMLSelectElement;
	expect(distance.value).toBe("custom");
	const custom = screen.getByRole("textbox", {
		name: "Custom distance (m)",
	}) as HTMLInputElement;
	expect(custom.value).toBe("21100");
	const half = within(distance).getByRole("option", {
		name: "Half marathon",
	}) as HTMLOptionElement;
	change("Distance", half.value);
	expect(
		screen.queryByRole("textbox", { name: "Custom distance (m)" }),
	).toBeNull();
	fireEvent.click(screen.getByRole("button", { name: "Save result" }));
	expect(
		await within(actual).findByRole("option", { name: /Half marathon/ }),
	).toBeDefined();
	expect(
		screen.queryByText(/Custom distance · eligible as a reference anchor/),
	).toBeNull();
});

test("shows equivalents and the two-result gap without empty goal columns", async () => {
	history.replaceState(null, "", "/performance");
	const half = {
		...race,
		event_name: "Spring Half",
		distance_mm: 21_097_500,
		finish_ms: 5_070_000,
	};
	const marathon = {
		...race,
		result_id: activity,
		event_name: "Spring Marathon",
		distance_mm: 42_195_000,
		finish_ms: 10_807_000,
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
		if (init?.method === "POST")
			return Response.json({
				version: "riegel-fixed-v1",
				exponent: 1.06,
				anchor: marathon,
				actuals: [half, marathon],
				target: null,
				rows: [
					{ distance_m: 3000, reference_s: 655.657 },
					{ distance_m: 5000, reference_s: 1126.774 },
					{ distance_m: 10000, reference_s: 2349.246 },
					{
						distance_m: 21097.5,
						actual_s: 5070,
						reference_s: 5183.384,
						actual_pace: 240.3128,
					},
					{
						distance_m: 42195,
						actual_s: 10807,
						reference_s: 10807,
						actual_pace: 256.1204,
						actual_gap: 15.8076,
					},
				].map((row) => ({
					actual_s: null,
					actual_pace: null,
					actual_gap: null,
					...row,
					target_s: null,
					target_pace: null,
					deficit: null,
					target_gap: null,
					gap_difference: null,
				})),
			});
		return Response.json({ items: [half, marathon], truncated: false });
	});
	render(<App />);
	await screen.findByRole("button", { name: "Edit Spring Half" });
	change("Reference anchor", marathon.result_id);
	change("Actual 21.0975 km", half.result_id);
	change("Actual 42.195 km", marathon.result_id);
	fireEvent.click(screen.getByRole("button", { name: "Calculate comparison" }));

	const times = await screen.findByRole("table", {
		name: "Finish times and paces",
	});
	expect(
		within(times).queryByRole("columnheader", { name: /Goal/ }),
	).toBeNull();
	const five = within(times).getByRole("row", { name: /^5 km/ });
	expect(within(five).getByText("0:18:47")).toBeDefined();
	expect(within(five).getByText("No result selected")).toBeDefined();

	const gaps = screen.getByRole("table", {
		name: "Adjacent pace gaps (sec/km)",
	});
	expect(within(gaps).queryByRole("columnheader", { name: /Goal/ })).toBeNull();
	expect(within(gaps).getAllByText("Need both results")).toHaveLength(3);
	expect(within(gaps).getByText("+15.81")).toBeDefined();
	expect(
		screen.getByText(/Enter a goal distance and finish time/),
	).toBeDefined();
});

test("keeps conversions separate and prefills a review with editable multi-select context", async () => {
	history.replaceState(null, "", "/performance");
	const finish = { ...race, tags: ["Windy"], execution: 4 };
	const point = {
		result: finish,
		personal_best: true,
		recent: true,
		representative: false,
	};
	const base = {
		distance_m: 3000,
		best: null,
		selected: null,
		history: [],
		best_gap: null,
		selected_gap: null,
		equivalents: [680],
		difference_pct: [null],
	};
	const ladder = {
		rows: [
			base,
			{
				...base,
				distance_m: 5000,
				best: finish,
				history: [point],
				equivalents: [1170],
				difference_pct: [0],
			},
		],
		anchors: [finish],
		version: "race-ladder-v2",
		reference_version: "riegel-fixed-v1",
		exponent: 1.06,
		first: "2026-01-01",
		through: "2026-12-31",
		unknown_timing: 0,
	};
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (url, init) => {
			if (init?.method === "PUT")
				return Response.json({ ...finish, revision: 2 });
			if (String(url).includes("/ladder?")) return Response.json(ladder);
			if (String(url).endsWith("/discovery")) return Response.json([]);
			return Response.json({ items: [finish], truncated: false });
		});
	render(<App />);
	const table = await screen.findByRole("table", { name: "Race ladder" });
	expect(within(table).getByText("No mark")).toBeDefined();
	const matrix = screen.getByRole("table", { name: "Equivalent performances" });
	expect(within(matrix).getByText("0:11:20")).toBeDefined();
	expect(
		within(matrix).getByText("Actual").parentElement?.textContent,
	).toContain("0:19:30.125");
	expect(within(matrix).queryByText(/%/)).toBeNull();
	fireEvent.click(within(table).getByRole("button", { name: "3 km" }));
	expect(screen.getByText(/No eligible finishes/)).toBeDefined();
	fireEvent.click(within(table).getByRole("button", { name: /Review 2026/ }));
	change("Current relevance", "Representative");
	fireEvent.click(screen.getByRole("button", { name: /Windy/ }));
	for (const name of ["Flat", "Hot", "Pacing"])
		fireEvent.click(screen.getByRole("button", { name }));
	fireEvent.click(screen.getByRole("button", { name: "Save result" }));
	await screen.findByRole("table", { name: "Race ladder" });
	const save = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
	expect(JSON.parse(String(save?.[1]?.body))).toMatchObject({
		execution: 4,
		tags: ["Flat", "Hot", "Pacing"],
		relevance: "Representative",
		finish_ms: race.finish_ms,
	});
});

test("a discovery opens an unsaved draft without treating recorded distance or elapsed time as official", async () => {
	history.replaceState(null, "", "/performance");
	const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
		Response.json(
			String(url).endsWith("/discovery")
				? [
						{
							activity_id: activity,
							name: "Road race",
							kind: "race",
							day: "2026-01-01",
							elapsed_s: 1200,
							distance_m: 5040,
							matches: [],
							dismissed: false,
						},
					]
				: { items: [], truncated: false },
		),
	);
	render(<App />);
	fireEvent.click(await screen.findByRole("button", { name: "Add result" }));
	expect(screen.getByDisplayValue("Road race")).toBeDefined();
	expect((screen.getByLabelText("Finish time") as HTMLInputElement).value).toBe(
		"",
	);
	expect((screen.getByLabelText("Distance") as HTMLSelectElement).value).toBe(
		"",
	);
	expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
		false,
	);
});

test("switches the matrix to linked workout observations without projecting a finish", async () => {
	const work = {
		id: activity,
		day: "2026-12-31",
		environment: "treadmill",
		seconds: [480, 480, 480],
		recovery: [120, 120],
		pace: 230,
		hr: 166,
		rpe: 7,
		corrected: true,
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
		String(url).includes("/shape?")
			? Response.json({
					version: "test",
					exponent: 1.06,
					through: work.day,
					rows: [
						{
							distance_m: 5000,
							anchor: race,
							reference_s: 1170,
							rep_band_s: [150, 480],
							best: race,
							history: [
								{ day: work.day, reference_s: 1170, race_s: null, sets: 1 },
							],
							recent_sets: 1,
							anchor_age_days: 50,
							matches: [],
							four_week_delta_s: 0,
							goal: {
								target_s: null,
								target_pace: null,
								deficit: null,
								reference_gap: null,
								target_gap: null,
								gap_difference: null,
							},
							latest: work,
							previous: {
								...work,
								day: "2026-06-24",
								pace: 241,
								corrected: false,
							},
							change: -11,
						},
					],
				})
			: Response.json({}),
	);
	render(<SpeedLadder onReview={() => {}} />);
	fireEvent.click(screen.getByRole("button", { name: "Current shape" }));
	const table = await screen.findByRole("table", { name: "Current shape" });
	expect(within(table).getByText("11.0 s faster")).toBeDefined();
	expect(screen.getByText("5 km evidence", { exact: false })).toBeDefined();
	change("Goal time", "invalid");
	fireEvent.click(screen.getByText("Compare goal"));
	expect(screen.getByRole("alert")).toBeDefined();
	change("Goal time", "3:00:00");
	fireEvent.click(screen.getByText("Compare goal"));
	await screen.findByText("Reference vs goal / km");
	expect(
		within(screen.getByRole("table", { name: "Current shape" }))
			.getByRole("link", { name: /3:50/ })
			.getAttribute("href"),
	).toBe(`/activities/${activity}`);
	fireEvent.click(screen.getByRole("button", { name: "Race history" }));
	expect(screen.queryByRole("table", { name: "Current shape" })).toBeNull();
});

test("previews a set, accepts a speed exception and clears overrides explicitly", async () => {
	const onChange = vi.fn();
	const data = {
		selection: 1,
		revision: 0,
		processing: id,
		stale: false,
		marked: true,
		calibrated_m: 1700,
		lap_total_m: 1600,
		paces: {},
		reps: [1, 3].map((seq) => ({ seq, seconds: 180, metres: 800 })),
	};
	const writes: unknown[] = [];
	vi.spyOn(globalThis, "fetch").mockImplementation(async (_, init) => {
		if (init?.method === "PUT") {
			const payload = JSON.parse(String(init.body));
			writes.push(payload.paces);
			return Response.json({
				...data,
				revision: writes.length,
				paces: payload.paces,
			});
		}
		return Response.json(data);
	});
	render(<IndoorPace id={activity} selection={1} onChange={onChange} />);
	await screen.findByLabelText("Set pace");
	change("Set pace", "3:30");
	fireEvent.click(screen.getByText("Apply to all work reps"));
	change("Lap 4 pace", "3:69");
	expect(screen.getByRole("alert")).toBeDefined();
	change("Lap 4 pace", "15");
	expect(writes).toEqual([]);
	fireEvent.click(screen.getByText("Save actual paces"));
	await screen.findByText("Actual paces saved.");
	fireEvent.click(screen.getByText("Clear all overrides"));
	fireEvent.click(screen.getByText("Save actual paces"));
	await screen.findByText("Garmin paces restored.");
	expect(writes).toEqual([{ "1": 210, "3": 240 }, {}]);
	expect(onChange).toHaveBeenCalledTimes(2);
});
