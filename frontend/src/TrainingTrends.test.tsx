// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { TrainingTrends } from "@/TrainingTrends";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

test("links calendar bars and rolling windows to their actual recording ranges", async () => {
	const point = {
		first: "2026-11-01",
		last: "2026-11-30",
		through: "2026-11-29",
		value: 5000,
		known_days: 21,
		complete_days: 21,
		days: 29,
		partial: true,
		covered_s: null,
		timer_s: null,
		profiles: [],
	};
	const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
		Response.json({
			version: "v1",
			input_method: "calendar-recordings-v1",
			as_of: point.through,
			timezone: "UTC",
			points: [point],
			comparison: null,
			weeks: [],
		}),
	);
	const openPeriod = vi.fn();
	render(
		<TrainingTrends
			method="month"
			asOf={point.through}
			timezone="UTC"
			openPeriod={openPeriod}
		/>,
	);
	const bar = await screen.findByRole("link", {
		name: /5.00 km, Known subtotal/,
	});
	const drilldown = new URL(bar.getAttribute("href") ?? "", location.origin);
	expect(drilldown.pathname).toBe("/");
	expect(drilldown.searchParams.get("first")).toBe(point.first);
	expect(drilldown.searchParams.get("last")).toBe(point.through);
	expect(
		new URLSearchParams(drilldown.searchParams.get("training") ?? "").get(
			"point",
		),
	).toBe(point.last);
	fireEvent.click(
		screen.getByRole("button", { name: "Open Training summary" }),
	);
	expect(openPeriod).toHaveBeenCalledWith(point.last);
	fireEvent.change(screen.getByLabelText("Trend view"), {
		target: { value: "rolling" },
	});
	await screen.findByLabelText("Window ending");
	fireEvent.change(screen.getByLabelText("Window"), {
		target: { value: "28" },
	});
	const rolling = await screen.findByRole("link", {
		name: "View activities in window",
	});
	const next = new URL(rolling.getAttribute("href") ?? "", location.origin);
	const chart = new URLSearchParams(next.searchParams.get("training") ?? "");
	expect(chart.get("view")).toBe("rolling");
	expect(chart.get("window")).toBe("28");
	expect(new URLSearchParams(location.search).get("window")).toBe("28");
	expect(fetch.mock.calls.map(([url]) => url)).toContainEqual(
		expect.stringContaining("mode=rolling&metric=distance&width=28"),
	);
});
