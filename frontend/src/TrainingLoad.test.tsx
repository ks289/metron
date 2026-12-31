// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { PeriodTrainingLoad } from "@/TrainingLoad";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

const metric = { value: 0, known: 1, eligible: 1 };
const rpe = {
	value: 326.2,
	scored: 3,
	eligible: 3,
	covered_s: 3262,
	timer_s: 3262,
	complete: true,
};
const trimp = { ...rpe, value: null, scored: 0, complete: false };
const report = {
	rpe_method: "rpe-timer-treadmill-v1",
	trimp_method: "banister-recording-mean-v1",
	coverage_gate: 0.9,
	rpe,
	trimp,
	external: {
		distance: { ...metric, value: 11200 },
		timer: { ...metric, value: 3262 },
		ascent: metric,
	},
	recordings: [],
	profiles: [],
	days: [
		{
			day: "2026-11-29",
			rpe: { ...rpe, value: null, eligible: 0 },
			trimp: { ...trimp, eligible: 0 },
		},
		{ day: "2026-11-30", rpe, trimp },
	],
	purposes: [
		{ purpose: "Tempo", rpe: { ...rpe, value: 200 }, trimp },
		{ purpose: "Unspecified", rpe: { ...rpe, value: 126.2 }, trimp },
	],
	first: "2026-11-29",
	through: "2026-11-30",
	chronological: true,
};

test("shows achieved load by day for weeks and months and keeps TRIMP separate", async () => {
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async () => Response.json(report));
	const props = { asOf: "2026-11-30", timezone: "Europe/London" };
	const { rerender } = render(<PeriodTrainingLoad {...props} method="week" />);
	const week = await screen.findByRole("region", {
		name: "Achieved load distribution",
	});
	expect(
		within(week).getByRole("heading", { name: "Achieved weekly load" }),
	).toBeDefined();
	expect(within(week).getAllByText("326.2")).toHaveLength(2);
	expect(within(week).getByText("No recordings")).toBeDefined();
	fireEvent.change(within(week).getByLabelText("Group by"), {
		target: { value: "purpose" },
	});
	const byPurpose = within(week).getByRole("table", {
		name: "Load by purpose",
	});
	expect(
		within(byPurpose).getByRole("rowheader", { name: "Tempo" }),
	).toBeDefined();
	expect(
		within(byPurpose).getByRole("rowheader", { name: "Unspecified" }),
	).toBeDefined();
	expect(within(week).getByText("326.2")).toBeDefined();
	expect(
		within(week)
			.getByRole("link", { name: "Review unspecified activities" })
			.getAttribute("href"),
	).toBe("/?first=2026-11-29&last=2026-11-30&purpose=unspecified");
	fireEvent.change(within(week).getByLabelText("Load measure"), {
		target: { value: "trimp" },
	});
	expect(within(week).getAllByText("Unavailable")).toHaveLength(3);
	expect(within(week).queryByText("326.2")).toBeNull();
	rerender(<PeriodTrainingLoad {...props} method="month" />);
	await screen.findByRole("heading", { name: "Achieved monthly load" });
	expect(screen.getByRole("table", { name: "Load by purpose" })).toBeDefined();
	expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
		expect.stringContaining("method=week"),
		expect.stringContaining("method=month"),
	]);
});

test("explains missing TRIMP inputs and lets the athlete choose the historical effective date", async () => {
	const recording = {
		activity_id: "fixture",
		day: "2026-11-30",
		selection: 1,
		processing_id: "fixture-processing",
		rating_activity_id: "fixture",
		rpe: {
			value: 80,
			timer_s: 1200,
			rating: 4,
			source: "fit",
			basis: "recording",
			reason: null,
		},
		trimp: {
			value: null,
			active_s: 1200,
			observed_s: 1200,
			mean_bpm: 150,
			out_of_range_s: 0,
			profile_revision: null,
			reason: "missing_hr_profile",
		},
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
		Response.json(
			String(url).endsWith("/profiles")
				? []
				: { ...report, recordings: [recording] },
		),
	);
	render(
		<PeriodTrainingLoad
			method="month"
			asOf="2026-11-30"
			timezone="Europe/London"
		/>,
	);
	fireEvent.change(await screen.findByLabelText("Load measure"), {
		target: { value: "trimp" },
	});
	expect(
		screen.getByText(
			"This period has recordings without an effective HR profile.",
		),
	).toBeDefined();
	fireEvent.click(screen.getByRole("button", { name: "Set up TRIMP" }));
	const profile = screen.getByRole("region", { name: "HR profile settings" });
	expect(document.activeElement).toBe(profile);
	const start = await within(profile).findByRole("button", {
		name: "Use period start (29 Nov)",
	});
	fireEvent.click(start);
	expect(
		within(profile).getByLabelText<HTMLInputElement>("Effective date").value,
	).toBe("2026-11-29");
	expect(
		within(profile).getByRole<HTMLButtonElement>("button", {
			name: "Save HR profile",
		}).disabled,
	).toBe(true);
});

test("labels fixed Garmin reanalysis and explains the manual override", async () => {
	const profile = {
		revision: 1,
		garmin_reference: true,
		effective_day: "2025-01-01",
		resting_bpm: 50,
		maximum_bpm: 190,
		coefficients: "banister_men",
		resting_source: "Garmin DEFAULT",
		maximum_source: "Garmin RUNNING",
		saved_at: "2026-11-30T09:00:00Z",
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
		Response.json(
			String(url).endsWith("/profiles")
				? [profile]
				: { ...report, profiles: [profile] },
		),
	);
	render(
		<PeriodTrainingLoad
			method="week"
			asOf="2026-11-30"
			timezone="Europe/London"
		/>,
	);
	await screen.findByText(/Garmin fixed reference across history/);
	fireEvent.click(screen.getByRole("button", { name: "TRIMP settings" }));
	await screen.findByText(/pauses automatic HR updates/);
});

test("connects each calculation button to its own explanation using the report coverage gate", async () => {
	vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
		Response.json({ ...report, coverage_gate: 0.85 }),
	);
	render(
		<PeriodTrainingLoad
			asOf="2026-11-30"
			timezone="Europe/London"
			method="week"
		/>,
	);
	for (const [name, explanation] of [
		["TRIMP", "at least 85%"],
		["RPE load", "treadmill rating"],
		["load distribution", "share of known RPE load"],
	]) {
		const button = await screen.findByRole("button", {
			name: `Explain ${name}`,
		});
		const panel = document.getElementById(
			button.getAttribute("popovertarget") ?? "",
		);
		expect(panel?.getAttribute("popover")).toBe("auto");
		expect(panel?.textContent).toContain(explanation);
	}
});
