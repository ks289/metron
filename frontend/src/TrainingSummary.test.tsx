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
	).toBe("/training/intensity?method=week&as_of=2026-12-09");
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
