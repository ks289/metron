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
import { duration } from "@/format";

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
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

test("preserves filters and recording focus in the detail link", async () => {
	history.replaceState(null, "", "/?environment=indoor&first=&last=2026-01-01");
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
	expect(fetch.mock.calls[0][0]).toBe(
		"/api/v1/activities?environment=indoor&last=2026-01-01",
	);
	expect(
		screen.getByRole("link", { name: "Next page" }).getAttribute("href"),
	).toContain("cursor=next");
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
	expect(await screen.findByRole("img", { name: /heart rate/i })).toBeDefined();
	expect(
		within(screen.getByRole("region", { name: "Laps" })).getByText("155 bpm"),
	).toBeDefined();
	expect(screen.getByText(/Garmin effort code 70/)).toBeDefined();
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
