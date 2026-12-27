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

const version = {
	track: "pace",
	revision: 1,
	effective_day: "2026-01-01",
	approved_at: "2026-01-05T12:00:00Z",
	supersedes: null,
	source: "field",
	evidence: null,
	reason: "Field assessment",
	lt1: 360,
	lt2: 300,
	near_lt1: null,
	near_lt2: null,
	marathon: null,
};

function change(name: string, value: string) {
	fireEvent.change(screen.getByLabelText(name), { target: { value } });
}

test("previews an effective interval before approving a same-date correction", async () => {
	history.replaceState(null, "", "/training/zones");
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (_url, init) => {
			if (init?.method === "POST")
				return Response.json({
					...version,
					...JSON.parse(String(init.body)),
					revision: 3,
				});
			return Response.json([
				{ ...version, revision: 2, effective_day: "2026-02-01" },
				version,
			]);
		});
	render(<App />);
	await screen.findByText(/Pace v1 · effective/);
	change("Effective local date", "2026-01-01");
	change("LT1 (min/km)", "6:00");
	change("LT2 (min/km)", "5:05");
	change("Reason", "Corrected field assessment");
	fireEvent.click(screen.getByRole("button", { name: "Review definition" }));
	expect(screen.getByText(/until 2026-02-01/)).toBeDefined();
	expect(screen.getByText(/Supersedes version 1/)).toBeDefined();
	expect(
		fetch.mock.calls.filter(([, init]) => init?.method === "POST"),
	).toHaveLength(0);
	fireEvent.click(screen.getByRole("button", { name: "Approve definition" }));
	await screen.findByText("Pace version 3 approved.");
	const saved = fetch.mock.calls.find(([, init]) => init?.method === "POST");
	expect(JSON.parse(String(saved?.[1]?.body))).toMatchObject({
		track: "pace",
		effective_day: "2026-01-01",
		expected_revision: 2,
		supersedes: 1,
		lt1: 360,
		lt2: 305,
	});
	expect(screen.getByText(/Pace v1 · effective/)).toBeDefined();
});

test("renders independent distribution and missing states and requests explicit reanalysis", async () => {
	history.replaceState(
		null,
		"",
		"/training/intensity?method=month&as_of=2026-01-15",
	);
	const absent = { seconds: null, eligible_seconds: 0, share: null };
	const axis = {
		usable_seconds: 600,
		zero_speed_seconds: 0,
		missing_signal_seconds: 0,
		classified_seconds: 600,
		domains_seconds: [360, 180, 60],
		domain_shares: [0.6, 0.3, 0.1],
		near_lt1: absent,
		near_lt2: absent,
	};
	const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
		Response.json({
			method: "sample-interval-zones-v1",
			max_gap_s: 1,
			scope: "2026-01-01",
			through: "2026-01-15",
			timezone: "Europe/London",
			zone_as_of: String(url).includes("current=true") ? "2026-01-16" : null,
			sources: [
				{
					activity_id: "id",
					selection: 1,
					processing_id: "processing",
					local_date: "2026-01-01",
					pace_revision: 1,
					hr_revision: null,
					marathon_revision: null,
				},
			],
			versions: [version],
			elapsed_seconds: 960,
			elapsed_recordings: 1,
			active_seconds: 720,
			timed_recordings: 1,
			unobserved_active_seconds: 120,
			pace: axis,
			hr: {
				...axis,
				usable_seconds: 480,
				missing_signal_seconds: 120,
				classified_seconds: 0,
				domains_seconds: null,
				domain_shares: null,
			},
			marathon: absent,
			reasons: { no_hr_version: 1 },
			discovery: null,
			undated_recordings: 0,
		}),
	);
	render(<App />);
	const table = await screen.findByRole("table");
	expect(within(table).getByText("60.0%")).toBeDefined();
	expect(within(table).getByText("10.0%")).toBeDefined();
	expect(
		screen.getByText(
			"Usable samples found. No approved zones apply to this time.",
		),
	).toBeDefined();
	expect(String(fetch.mock.calls[0][0])).toContain("method=month");
	fireEvent.click(
		screen.getByRole("checkbox", { name: "Reanalyse with current zones" }),
	);
	await screen.findByText(/Current approved zones as of 2026-01-16/);
	expect(String(fetch.mock.calls.at(-1)?.[0])).toContain("current=true");
});
