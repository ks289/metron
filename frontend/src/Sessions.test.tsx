// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { SessionPanel } from "@/Sessions";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

function fixture() {
	const recordings = [
		{ id: "a1", title: "Run to gym", indoor: null, distance_m: 2000 },
		{ id: "a2", title: "Treadmill", indoor: true, distance_m: 8000 },
		{ id: "a3", title: "Run home", indoor: null, distance_m: 2000 },
	].map((row, index) => ({
		...row,
		selection: 1,
		start_at_utc: `2026-09-09T1${index}:00:00Z`,
		local_date: "2026-09-09",
		date_source: "fit_offset",
		timer_duration_s: 1200,
	}));
	const sources = recordings.map((recording, index) => ({
		recording,
		processing_id: `p${index + 1}`,
		elapsed_s: 1200,
		effort: {
			effective: [2, 7, 3][index],
			source: "fit",
			local: null,
			fit_raw: [20, 70, 30][index],
			connect_raw: [20, 70, 30][index],
		},
	}));
	const member = recordings.map((r, i) => ({
		activity_id: r.id,
		role: ["warmup", "main", "cooldown"][i],
		segments: [],
	}));
	const main = {
		pieces: 1,
		timer_s: 1200,
		timer_complete: true,
		distance_m: 8000,
		distance_complete: true,
		pace_s_km: 150,
		pace_complete: true,
		paired_s: 1200,
		hr_bpm: 150,
		hr_s: 1000,
	};
	const session = { id: "a2", revision: 0, recordings, gaps_s: [250, 290] };
	return {
		anchor_id: "a2",
		revision: 0,
		nearby: sources,
		session: {
			session,
			members: member,
			sources,
			segments: [],
			chronological: true,
			whole: {
				...main,
				pieces: 3,
				distance_m: 12000,
				timer_s: 3600,
				pace_s_km: 300,
			},
			main,
			recovery: { ...main, pieces: 0 },
			rpe_activity_id: "a2",
			rpe: sources[1].effort,
		},
	};
}

test("opens an automatic treadmill group, shows whole-workout RPE and saves a work lap", async () => {
	history.replaceState(null, "", "/sessions/a2");
	const data = fixture();
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (url, init) => {
			if (String(url).includes("/session-editor"))
				return Response.json({
					laps: [
						{
							seq: 0,
							start_s: 60,
							end_s: 120,
							timer_s: 60,
							distance_m: 300,
							label: "active",
							boundary_source: "recorded_end",
							step: 1,
						},
					],
					start_s: null,
					end_s: null,
				});
			if (String(url).includes("/stream")) {
				return Response.json({ detail: "no_data" }, { status: 404 });
			}
			if (init?.method === "PUT")
				return Response.json({ ...data, revision: 1 });
			return Response.json(data);
		});
	render(<SessionPanel id="a2" activity />);
	expect(await screen.findByText(/Automatically grouped/)).toBeDefined();
	const comparison = screen.getByRole("table", { name: "Session comparison" });
	expect(within(comparison).getByText("12.00 km")).toBeDefined();
	expect(within(comparison).getByText("8.00 km")).toBeDefined();
	expect(
		screen.getByRole("link", { name: "Whole workout recording" }).parentElement
			?.textContent,
	).toContain("7/10 · Garmin FIT");
	expect(screen.getByText(/Recording RPE · 2\/10/)).toBeDefined();
	fireEvent.click(screen.getByRole("button", { name: "Edit session" }));
	fireEvent.click(screen.getAllByRole("button", { name: /Edit segments/ })[1]);
	await screen.findByRole("option", { name: /Lap 1/ });
	fireEvent.change(screen.getByLabelText("Recorded lap"), {
		target: { value: "0" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Add lap" }));
	expect(screen.getByText(/Segment set to 1:00–2:00/)).toBeDefined();
	fireEvent.click(screen.getByRole("button", { name: "Save session" }));
	expect(await screen.findByText("Session saved.")).toBeDefined();
	const payload = fetch.mock.calls.find(
		([, init]) => init?.method === "PUT",
	)?.[1]?.body;
	expect(JSON.parse(String(payload)).members[1].segments).toEqual([
		{
			start_s: 60,
			end_s: 120,
			role: "work",
			selection: 1,
			processing_id: "p2",
			lap: 0,
		},
	]);
});

test("ungrouping an automatic session returns to its independent recording view", async () => {
	history.replaceState(null, "", "/sessions/a2");
	const data = fixture();
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (_url, init) =>
			Response.json(
				init?.method === "PUT" ? { ...data, revision: 1, session: null } : data,
			),
		);
	render(<SessionPanel id="a2" activity />);
	fireEvent.click(
		await screen.findByRole("button", { name: "Ungroup session" }),
	);
	expect(await screen.findByText("Session ungrouped.")).toBeDefined();
	expect(screen.getByRole("button", { name: "Build session" })).toBeDefined();
	const payload = fetch.mock.calls.find(
		([, init]) => init?.method === "PUT",
	)?.[1]?.body;
	expect(JSON.parse(String(payload))).toEqual({
		expected_revision: 0,
		members: [],
	});
});
