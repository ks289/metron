// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { WorkoutStructure } from "@/WorkoutStructure";

afterEach(cleanup);

test("shows the candidate and opens its source segments", () => {
	render(
		<WorkoutStructure
			pending={false}
			analysis={{
				proposal: {
					purpose: "Easy",
					status: "candidate",
					reason: "easy_effort_without_reference",
				},
				structure: {
					shape: "strides",
					method: "fit",
					main_s: 120,
					coverage_s: 120,
					main_hr: 130,
					pace_s_km: 325,
					blocks: [{ start_s: 0, end_s: 20, role: "work", lap: 1 }],
				},
				rpe: 3,
				race_day: null,
				reference_pace_s_km: null,
				hr_zone_revision: null,
			}}
		/>,
	);
	expect(screen.getByText("Possible purpose · Easy")).toBeDefined();
	fireEvent.click(screen.getByText("Detected segments"));
	const table = screen.getByRole("table", { name: "Detected segments" });
	expect(within(table).getByRole("rowheader", { name: "Work" })).toBeDefined();
	expect(
		within(table).getByRole("link", { name: "2" }).getAttribute("href"),
	).toBe("#laps-title");
});
