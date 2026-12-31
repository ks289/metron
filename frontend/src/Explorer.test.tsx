// @vitest-environment jsdom
import {
	act,
	cleanup,
	fireEvent,
	render,
	screen,
	waitFor,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "@/App";
import { duration } from "@/format";
import { RunningSplits } from "@/RunningSplits";

const id = "00000000-0000-0000-0000-000000000001";
const row = {
	id,
	title: "Treadmill test",
	selection: 1,
	local_date: "2026-01-01",
	start_at_utc: "2026-01-01T15:00:00Z",
	indoor: true,
	date_source: "selected_listing",
	distance_m: 5000,
	timer_duration_s: 1500,
};
const detail = {
	recording: row,
	summary: {
		distance_m: 5000,
		timer_duration_s: 1500,
		elapsed_duration_s: 1560,
		moving_duration_s: null,
		avg_hr_bpm: 155,
		avg_speed_m_s: 3.2,
		avg_cadence_steps_min: null,
		elevation_gain_m: 0,
		field_notes: [
			{
				field: "moving_duration_s",
				code: "not_fetched",
				source_field: "movingDuration",
			},
		],
	},
	laps: 1,
	samples: 4,
	timer_events: 2,
	pending: true,
	decoder_version: "1",
	mapping_version: "fit-v1",
	connect_selected: true,
	connect_distance_m: 5000,
	connect_rpe_raw: 70,
};
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

test("preserves filters and recording focus in the detail link", async () => {
	const training = "period=month&end=2026-01-31&point=2026-01-31&view=calendar";
	const query = new URLSearchParams({
		environment: "indoor",
		first: "",
		last: "2026-01-01",
		training,
	});
	history.replaceState(null, "", `/?${query}`);
	const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(
		Response.json({
			items: [row],
			next_cursor: "next",
			undated: 1,
		}),
	);
	render(<App />);
	const link = await screen.findByRole("link", { name: row.title });
	expect(link.getAttribute("href")).toContain("focus");
	expect(link.getAttribute("href")).toContain(id);
	const detailQuery = new URL(link.getAttribute("href") ?? "", location.origin)
		.searchParams;
	expect(
		new URLSearchParams(detailQuery.get("back") ?? "").get("training"),
	).toBe(training);
	expect(
		screen
			.getByRole("link", { name: "Back to Training trends" })
			.getAttribute("href"),
	).toBe(`/training?${training}#training-trends`);
	expect(fetch.mock.calls.map(([url]) => url)).toContain(
		"/api/v1/activities?environment=indoor&last=2026-01-01",
	);
	expect(screen.getByRole("button", { name: "Load more" })).toBeDefined();
	expect(screen.getByText(/unknown local dates/)).toBeDefined();
});

test("shows selected evidence, updates the signal and reports a stale selection", async () => {
	history.replaceState(null, "", `/activities/${id}?back=environment%3Dindoor`);
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (path) => {
			const url = String(path);
			if (url.includes("/laps"))
				return Response.json({
					items: [
						{
							seq: 0,
							distance_m: 5000,
							timer_s: 1500,
							elapsed_s: 1560,
							avg_hr_bpm: 155,
							avg_cadence_steps_min: null,
						},
					],
					next_offset: null,
				});
			if (url.includes("signal=pace"))
				return Response.json({ detail: "selection_changed" }, { status: 409 });
			if (url.includes("/stream"))
				return Response.json({
					points: [
						{ seq: 0, elapsed_s: 0, value: 150, segment: 0 },
						{ seq: 1, elapsed_s: 1, value: 152, segment: 0 },
						{ seq: 3, elapsed_s: 5, value: 160, segment: 1 },
					],
					smoothed_points: url.includes("smooth=true")
						? [
								{ seq: 0, elapsed_s: 0, value: 150, segment: 0 },
								{ seq: 1, elapsed_s: 1, value: 152, segment: 0 },
								{ seq: 3, elapsed_s: 5, value: 160, segment: 1 },
							]
						: null,
					smoothing_window_s: url.includes("smooth=true") ? 15 : null,
					start_s: 0,
					end_s: 10,
					available: 3,
					examined: 4,
					sampled: false,
					more: false,
					unit: "bpm",
				});
			return Response.json(detail);
		});
	render(<App />);
	await screen.findByRole("heading", { name: row.title });
	expect(
		screen.getByRole("link", { name: "← Activities" }).getAttribute("href"),
	).toBe("/?environment=indoor");
	expect(screen.getByText(/awaiting approval/)).toBeDefined();
	const plot = await screen.findByRole("img", { name: /heart rate/i });
	const inspect = screen.getByRole("slider", { name: /inspect heart rate/i });
	inspect.focus();
	fireEvent.keyDown(inspect, { key: "ArrowRight" });
	expect(inspect.getAttribute("aria-valuetext")).toBe(
		"0:00 elapsed, 150 bpm, 15-second median",
	);
	fireEvent.keyDown(inspect, { key: "End" });
	expect(screen.getByText("160 bpm")).toBeDefined();
	fireEvent.keyDown(inspect, { key: "Escape" });
	expect(screen.queryByText("160 bpm")).toBeNull();
	vi.spyOn(plot, "getBoundingClientRect").mockReturnValue({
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
	function pointer(type: string, clientX: number, pointerType: string) {
		fireEvent(
			plot,
			Object.assign(new MouseEvent(type, { clientX, bubbles: true }), {
				pointerType,
			}),
		);
	}
	pointer("pointermove", 88, "mouse");
	expect(inspect.getAttribute("aria-valuetext")).toBe(
		"0:01 elapsed, 152 bpm, 15-second median",
	);
	pointer("pointermove", 240, "mouse");
	expect(inspect.getAttribute("aria-valuetext")).toMatch(
		/156 bpm, Estimated across gap/,
	);
	pointer("pointerup", 400, "touch");
	expect(inspect.getAttribute("aria-valuetext")).toBe(
		"0:05 elapsed, 160 bpm, 15-second median",
	);
	expect(
		within(screen.getByRole("region", { name: "Laps" })).getByText("155 bpm"),
	).toBeDefined();
	expect(screen.getByText(/Garmin effort code 70/)).toBeDefined();
	await screen.findByText(/median of 15-second sample windows/i);
	expect(screen.queryByRole("checkbox", { name: "Smooth curve" })).toBeNull();
	fireEvent.change(screen.getByRole("combobox", { name: "Signal" }), {
		target: { value: "pace" },
	});
	await screen.findByRole("link", { name: "Reload recording" });
	expect(
		fetch.mock.calls.some(([url]) =>
			String(url).includes("selection=1&signal=pace"),
		),
	).toBe(true);
});

test("appends more records automatically and applies a new filter immediately", async () => {
	let intersection: (() => void) | undefined;
	vi.stubGlobal(
		"IntersectionObserver",
		class {
			constructor(callback: IntersectionObserverCallback) {
				intersection = () =>
					callback(
						[{ isIntersecting: true } as IntersectionObserverEntry],
						this as unknown as IntersectionObserver,
					);
			}
			observe() {}
			disconnect() {}
		},
	);
	const nextRow = {
		...row,
		id: "00000000-0000-0000-0000-000000000002",
		title: "Easy run",
	};
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (path) => {
			const value = String(path);
			if (value.includes("environment=outdoor"))
				return Response.json({
					items: [nextRow],
					next_cursor: null,
					undated: 0,
				});
			if (value.includes("cursor=next"))
				return Response.json({
					items: [row, nextRow],
					next_cursor: null,
					undated: 0,
				});
			return Response.json({ items: [row], next_cursor: "next", undated: 0 });
		});
	render(<App />);
	await screen.findByRole("button", { name: "Load more" });
	await waitFor(() => expect(intersection).toBeDefined());
	act(() => {
		intersection?.();
		intersection?.();
	});
	const next = await screen.findByRole("link", { name: "Easy run" });
	expect(next.getAttribute("href")).toContain("cursor%3Dnext");
	expect(screen.getAllByRole("link", { name: row.title })).toHaveLength(1);
	expect(
		fetch.mock.calls.filter(([url]) => String(url).includes("cursor=next")),
	).toHaveLength(1);
	fireEvent.change(screen.getByRole("combobox", { name: "Environment" }), {
		target: { value: "outdoor" },
	});
	expect(location.search).toBe("?environment=outdoor");
	await screen.findByRole("link", { name: "Easy run" });
	expect(screen.queryByRole("link", { name: row.title })).toBeNull();
});

test("keeps loaded rows on a page failure and aborts a retry when filters change", async () => {
	let attempts = 0;
	let pending: AbortSignal | undefined | null;
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (path, options) => {
			const url = String(path);
			if (url.includes("cursor=next")) {
				attempts++;
				if (attempts === 1)
					return Response.json({ detail: "unavailable" }, { status: 503 });
				pending = options?.signal;
				return new Promise((_resolve, reject) =>
					pending?.addEventListener("abort", () => reject(pending?.reason), {
						once: true,
					}),
				);
			}
			if (url.includes("first="))
				return Response.json({ items: [], next_cursor: null, undated: 0 });
			return Response.json({ items: [row], next_cursor: "next", undated: 0 });
		});
	render(<App />);
	fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
	fireEvent.click(
		await screen.findByRole("button", { name: "Retry loading more" }),
	);
	expect(screen.getByRole("link", { name: row.title })).toBeDefined();
	fireEvent.change(screen.getByLabelText("From"), {
		target: { value: "2026-01-02" },
	});
	await screen.findByText("No recordings match these filters.");
	expect(pending?.aborted).toBe(true);
	fireEvent.change(screen.getByLabelText("Through"), {
		target: { value: "2026-01-01" },
	});
	expect(screen.getByRole("alert").textContent).toMatch(/end date/);
	expect(fetch.mock.calls.some(([url]) => String(url).includes("last="))).toBe(
		false,
	);
});

test("rejects an invalid response", async () => {
	vi.spyOn(globalThis, "fetch").mockResolvedValue(
		Response.json({
			items: [{ ...row, distance_m: "5000" }],
			next_cursor: null,
			undated: 0,
		}),
	);
	render(<App />);
	expect(await screen.findByRole("alert")).toBeDefined();
});

test.each([
	[null, "Unavailable"],
	[0, "0:00"],
	[59.9, "1:00"],
	[3661, "1:01:01"],
] as const)("formats a duration of %s", (value, expected) =>
	expect(duration(value)).toBe(expected),
);

test.each(["older", "malformed"] as const)(
	"handles a %s signal response",
	async (variant) => {
		history.replaceState(null, "", `/activities/${id}`);
		vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => {
			const url = String(path);
			if (url.includes("/laps"))
				return Response.json({ items: [], next_offset: null });
			if (url.includes("/stream"))
				return Response.json({
					points: [{ seq: 0, elapsed_s: 0, value: 150, segment: 0 }],
					start_s: 0,
					end_s: 10,
					available: 1,
					examined: 1,
					sampled: false,
					more: false,
					unit: "bpm",
					...(variant === "malformed" ? { smoothed_points: "invalid" } : {}),
				});
			return Response.json(detail);
		});
		render(<App />);
		if (variant === "malformed") {
			expect(await screen.findByRole("alert")).toBeDefined();
			return;
		}
		await screen.findByRole("img", { name: /heart rate/i });
		await screen.findByText(/restart the local backend to use smoothing/i);
		expect(screen.getByRole("img", { name: /heart rate/i })).toBeDefined();
		expect(screen.queryByRole("alert")).toBeNull();
	},
);

test("reprojects the activity name after saving a purpose override", async () => {
	history.replaceState(null, "", `/activities/${id}`);
	let savedPurpose: string | null = null;
	const request = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (path, init) => {
			const url = String(path);
			if (url.endsWith("/annotation")) {
				if (init?.method === "PUT")
					savedPurpose = JSON.parse(String(init.body)).purpose;
				return Response.json({
					revision: savedPurpose ? 1 : 0,
					saved_at: null,
					note: null,
					rpe: null,
					purpose: savedPurpose,
				});
			}
			if (url.includes("/laps"))
				return Response.json({ items: [], next_offset: null });
			if (url.includes("/stream"))
				return Response.json({
					points: [],
					smoothed_points: null,
					smoothing_window_s: null,
					start_s: 0,
					end_s: 0,
					available: 0,
					examined: 0,
					sampled: false,
					more: false,
					unit: "bpm",
				});
			return Response.json({
				...detail,
				recording: {
					...row,
					title: savedPurpose
						? "5km - Recovery - 01/01/2026"
						: "5km - Easy - 01/01/2026",
				},
				source_title: "Easy treadmill",
				purpose_options: ["Easy", "Recovery"],
				purpose: {
					suggested: "Easy",
					override: savedPurpose,
					effective: savedPurpose ?? "Easy",
					reason: "garmin_title",
					method: "recording-purpose-v1",
				},
			});
		});
	render(<App />);
	await screen.findByRole("heading", { name: "5km - Easy - 01/01/2026" });
	fireEvent.click(
		await screen.findByRole("button", { name: "Edit notes and effort" }),
	);
	fireEvent.change(screen.getByRole("combobox", { name: "Intended purpose" }), {
		target: { value: "Recovery" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Save" }));
	await screen.findByRole("heading", { name: "5km - Recovery - 01/01/2026" });
	expect(
		screen.getByText("Original Garmin title: Easy treadmill"),
	).toBeDefined();
	expect(
		request.mock.calls.filter(([url]) => String(url).endsWith(id)),
	).toHaveLength(2);
});

test("filters by effective purpose or unspecified", async () => {
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (path) => {
			const query = new URL(String(path), "http://localhost").searchParams;
			const purpose = query.get("purpose");
			return Response.json({
				items: [
					{
						...row,
						title:
							purpose === "unspecified"
								? "5km - Unspecified - 01/01/2026"
								: "5km - Tempo - 01/01/2026",
					},
				],
				purpose_options: ["Tempo", "Intervals"],
				next_cursor: null,
				undated: 0,
			});
		});
	render(<App />);
	await screen.findByRole("option", { name: "Tempo" });
	fireEvent.change(screen.getByRole("combobox", { name: "Purpose" }), {
		target: { value: "Tempo" },
	});
	await screen.findByRole("link", { name: "5km - Tempo - 01/01/2026" });
	fireEvent.change(screen.getByRole("combobox", { name: "Purpose" }), {
		target: { value: "unspecified" },
	});
	await screen.findByRole("link", { name: "5km - Unspecified - 01/01/2026" });
	expect(location.search).toBe("?purpose=unspecified");
	expect(
		fetch.mock.calls.some(([url]) => String(url).endsWith("?purpose=Tempo")),
	).toBe(true);
});

test("nests one session across pages, filters its parts and restores member focus", async () => {
	const warmup = { ...row, id: "a11", title: "Run to gym", indoor: null };
	const cooldown = { ...row, id: "a13", title: "Run home", indoor: null };
	const group = {
		id: row.id,
		revision: 0,
		recordings: [warmup, row, cooldown],
		gaps_s: [250, 290],
		roles: {
			[warmup.id]: "warmup",
			[row.id]: "main",
			[cooldown.id]: "cooldown",
		},
		whole_distance_m: 15000,
		whole_timer_s: 4500,
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => {
		const url = String(path);
		if (url.endsWith("/sessions")) return Response.json([group]);
		const search = new URL(url, location.origin).searchParams;
		if (search.get("environment") === "indoor")
			return Response.json({ items: [row], next_cursor: null, undated: 0 });
		if (search.get("cursor"))
			return Response.json({
				items: [row, warmup],
				next_cursor: null,
				undated: 0,
			});
		return Response.json({
			items: [cooldown],
			next_cursor: "next",
			undated: 0,
		});
	});
	render(<App />);
	const session = await screen.findByRole("link", {
		name: "Treadmill session",
	});
	expect(session.getAttribute("href")).toContain(`/activities/${row.id}?`);
	expect(session.getAttribute("href")).toContain("view=session");
	expect(screen.queryByRole("link", { name: "Sessions" })).toBeNull();
	expect(screen.getByText("15.00 km")).toBeDefined();
	expect(screen.queryByRole("link", { name: "Run home" })).toBeNull();
	fireEvent.click(
		screen.getByRole("button", {
			name: /Show recordings for Treadmill session/,
		}),
	);
	expect(screen.getByRole("link", { name: "Run to gym" })).toBeDefined();
	expect(screen.getByText("Cool-down")).toBeDefined();

	fireEvent.click(screen.getByRole("button", { name: "Load more" }));
	await screen.findByRole("button", { name: "All results loaded" });
	expect(
		screen.getAllByRole("link", { name: "Treadmill session" }),
	).toHaveLength(1);
	expect(screen.getAllByRole("link", { name: "Run to gym" })).toHaveLength(1);
	const warmupLink = screen.getByRole("link", { name: "Run to gym" });
	const back = new URL(
		warmupLink.getAttribute("href") ?? "",
		location.origin,
	).searchParams.get("back");
	expect(back).toBe("cursor=next&focus=a11");

	fireEvent.change(screen.getByRole("combobox", { name: "Environment" }), {
		target: { value: "indoor" },
	});
	await screen.findByText("1 of 3 recordings");
	expect(screen.getByRole("link", { name: row.title })).toBeDefined();
	expect(screen.queryByRole("link", { name: "Run to gym" })).toBeNull();
	expect(screen.getByText("Whole session")).toBeDefined();

	cleanup();
	history.replaceState(null, "", `/?${back}`);
	render(<App />);
	await screen.findByRole("link", { name: "Treadmill session" });
	expect(document.activeElement).toBe(
		screen.getByRole("link", { name: "Run to gym" }),
	);
});

test("separates running kilometres, partial splits and timer pauses", async () => {
	vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
		Response.json({
			version: "fixture",
			issue: null,
			active_s: 1500,
			pause_s: 43,
			running_s: 450,
			walking_s: 600,
			stationary_s: 400,
			uncertain_s: 50,
			running_m: 1500,
			pace_s_km: 300,
			corrected_s: 300,
			splits: [
				{ number: 1, time_s: 300, distance_m: 1000, pace_s_km: 300 },
				{ number: 2, time_s: 150, distance_m: 500, pace_s_km: 300 },
			],
		}),
	);
	render(<RunningSplits recording={row} />);
	const table = await screen.findByRole("table", {
		name: "Running-only kilometre splits",
	});
	expect(
		within(table)
			.getAllByRole("columnheader")
			.map((h) => h.textContent),
	).toEqual(["Split", "Distance", "Time", "Pace"]);
	expect(within(table).getByText("2 · partial")).toBeDefined();
	expect(screen.getByText("0:43")).toBeDefined();
	expect(
		screen.getByText(/Saved treadmill pace applied to 5:00/),
	).toBeDefined();
});

test("explains a missing splits route on an older server", async () => {
	vi.spyOn(globalThis, "fetch").mockResolvedValue(
		Response.json({ detail: "Not Found" }, { status: 404 }),
	);
	render(<RunningSplits recording={row} />);
	expect(await screen.findByText("./start.sh")).toBeDefined();
	expect(screen.queryByText("Retry splits")).toBeNull();
});
