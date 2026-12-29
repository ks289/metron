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

test("shows known subtotal, incomplete discovery and the exact recording link", async () => {
	history.replaceState(null, "", "/training");
	const request = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
		Response.json({
			method: "week",
			version: "calendar-recordings-v1",
			as_of: "2026-12-09",
			timezone: "Europe/London",
			read_at: "2026-12-10T00:00:00Z",
			undated_recordings: 1,
			undated_issues: 0,
			unpublished_operations: 0,
			periods: [
				{
					first: "2026-12-07",
					last: "2026-12-13",
					through: "2026-12-09",
					in_progress: true,
					recordings: 3,
					running_days: 2,
					distance_m: { value: 6500, known: 2, eligible: 3 },
					timer_s: { value: 2760, known: 3, eligible: 3 },
					elapsed_s: { value: 2880, known: 3, eligible: 3 },
					elevation_m: { value: null, known: 0, eligible: 3 },
					coverage: {
						checked: 1,
						provisional: 1,
						unchecked: 1,
						unresolved: 1,
						oldest_check: null,
						newest_check: null,
					},
				},
			],
		}),
	);
	render(<App />);
	const table = await screen.findByRole("table");
	expect(within(table).getByText("6.50 km")).toBeDefined();
	expect(within(table).getByText(/Known subtotal/)).toBeDefined();
	expect(within(table).getByText("46:00")).toBeDefined();
	expect(within(table).getByText("Unavailable")).toBeDefined();
	expect(
		within(table).getByText(/1 provisional · 1 unchecked · 1 unresolved/),
	).toBeDefined();
	expect(
		within(table)
			.getByRole("link", { name: "07/12/2026 – 13/12/2026" })
			.getAttribute("href"),
	).toBe("/?first=2026-12-07&last=2026-12-09");
	expect(
		within(table)
			.getByRole("link", { name: /Intensity for 07\/12\/2026/ })
			.getAttribute("href"),
	).toBe("/training?period=week&end=2026-12-13&zones=current#training-zones");
	expect(screen.getByText(/1 undated recordings/)).toBeDefined();
	fireEvent.click(screen.getByRole("button", { name: "Monthly" }));
	await screen.findByRole("link", { name: "December 2026" });
	expect(
		request.mock.calls.some(([url]) => String(url).includes("method=month")),
	).toBe(true);
});

test("reports a backend failure", async () => {
	history.replaceState(null, "", "/training");
	vi.spyOn(globalThis, "fetch").mockResolvedValue(
		Response.json({ detail: "unavailable" }, { status: 503 }),
	);
	render(<App />);
	expect(await screen.findByRole("alert")).toBeDefined();
});

test("navigates only by calendar period endings", async () => {
	history.replaceState(null, "", "/training?period=week&end=2024-02-22");
	vi.spyOn(globalThis, "fetch").mockImplementation(
		async () => new Response(null, { status: 503 }),
	);
	render(<App />);

	const week = screen.getByLabelText<HTMLSelectElement>("Week ending");
	expect(week.value).toBe("2024-02-25");
	expect(
		[...week.options].every(({ value }) => new Date(value).getUTCDay() === 0),
	).toBe(true);

	fireEvent.click(screen.getByRole("button", { name: "Monthly" }));
	const month = screen.getByLabelText<HTMLSelectElement>("Month ending");
	expect(month.value).toBe("2024-02-29");
	expect(window.location.search).toContain("period=month&end=2024-02-29");
	fireEvent.click(screen.getByRole("button", { name: "Weekly" }));
	expect(screen.getByLabelText<HTMLSelectElement>("Week ending").value).toBe(
		"2024-02-25",
	);
	fireEvent.click(screen.getByRole("button", { name: "Monthly" }));

	fireEvent.click(screen.getByRole("button", { name: "Latest" }));
	const activeMonth = screen.getByLabelText<HTMLSelectElement>("Month ending");
	const latest = activeMonth.value;
	fireEvent.click(screen.getByRole("button", { name: "Previous" }));
	const previous = new Date(latest);
	previous.setUTCDate(0);
	expect(activeMonth.value).toBe(previous.toISOString().slice(0, 10));
	fireEvent.click(screen.getByRole("button", { name: "Next" }));
	expect(activeMonth.value).toBe(latest);
	expect(
		screen.getByRole<HTMLButtonElement>("button", { name: "Next" }).disabled,
	).toBe(true);
	await screen.findByRole("alert");
});

test.each([
	{ end: "2024-05-31", label: "31 May 2024" },
	{ end: "2024-04-30", label: "30 Apr 2024" },
])("opens and focuses the totals for $end", async ({ end, label }) => {
	history.replaceState(null, "", "/training?period=month&end=2024-05-31");
	const points = ["2024-04", "2024-05"].map((month, index) => ({
		first: `${month}-01`,
		last: `${month}-${30 + index}`,
		through: `${month}-${30 + index}`,
		value: 5000,
		known_days: 30 + index,
		complete_days: 30 + index,
		days: 30 + index,
		partial: false,
		covered_s: null,
		timer_s: null,
		profiles: [],
	}));
	const request = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (url) =>
			String(url).includes("/training/trends")
				? Response.json({
						version: "v1",
						input_method: "calendar-recordings-v1",
						as_of: "2024-05-31",
						timezone: "UTC",
						points,
						comparison: null,
						weeks: [],
					})
				: new Response(null, { status: 503 }),
		);
	render(<App />);
	const bar = await screen.findByRole("link", {
		name: new RegExp(`to ${end},`),
	});
	fireEvent.focus(bar);
	fireEvent.click(
		screen.getByRole("button", { name: "Open Training summary" }),
	);
	const heading = screen.getByRole("heading", {
		name: `Monthly totals · ${label}`,
	});
	expect(document.activeElement).toBe(heading);
	expect(location.hash).toBe("#period-summary");
	expect(new URLSearchParams(location.search).get("end")).toBe(end);
	expect(
		request.mock.calls.some(([url]) => {
			const requestUrl = new URL(String(url), location.origin);
			return (
				requestUrl.pathname === "/api/v1/training/summary" &&
				requestUrl.searchParams.get("as_of") === end
			);
		}),
	).toBe(true);
});
