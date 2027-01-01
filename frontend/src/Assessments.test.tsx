// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Assessments } from "@/Assessments";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("records a standalone stage, then opens its saved evidence", async () => {
	const catalogue = {
		version: "assessment-v1",
		templates: [
			{
				family: "field_threshold",
				label: "Field threshold",
				suggested: ["pace"],
			},
			{ family: "lactate", label: "Lactate step test", suggested: ["lactate"] },
		],
		metrics: [
			{ key: "pace", label: "Pace or speed", units: ["s/km"] },
			{ key: "lactate", label: "Blood lactate", units: ["mmol/L"] },
		],
	};
	let saved: Record<string, unknown> | undefined;
	vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
		const url = new URL(String(input), "http://127.0.0.1");
		if (init?.method === "PUT") {
			const { expected_revision, ...body } = JSON.parse(String(init.body));
			expect(expected_revision).toBe(0);
			saved = {
				...body,
				assessment_id: "fixture",
				revision: 1,
				saved_at: "2026-12-01T12:00:00Z",
				template_version: "assessment-v1",
				recording_evidence: null,
				race_evidence: null,
			};
			return Response.json(saved);
		}
		if (url.pathname.endsWith("/templates")) return Response.json(catalogue);
		return Response.json({
			items: saved ? [saved] : [],
			next_offset: null,
			truncated: false,
			next_cursor: null,
		});
	});
	render(<Assessments />);
	fireEvent.click(screen.getByRole("button", { name: "Record assessment" }));
	await screen.findByRole("heading", { name: "Record assessment" });
	fireEvent.change(screen.getByLabelText("Assessment name"), {
		target: { value: "Synthetic stages" },
	});
	fireEvent.change(screen.getByLabelText("Assessment type", { exact: true }), {
		target: { value: "lactate" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Add stage" }));
	const stage = screen.getByRole("group", { name: "Stage 1" });
	fireEvent.click(
		within(stage).getByRole("button", { name: "Add observation" }),
	);
	fireEvent.change(within(stage).getByLabelText("Value"), {
		target: { value: "3.1" },
	});
	fireEvent.change(within(stage).getByLabelText("Source"), {
		target: { value: "lab_reported" },
	});
	fireEvent.change(within(stage).getByLabelText(/Sample timing/), {
		target: { value: "20" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Save assessment" }));
	await screen.findByRole("heading", { name: /Synthetic stages/ });
	fireEvent.click(screen.getByText("Measurements and stages"));
	expect(
		screen.getByText(/3.1 mmol\/L · Lab reported · Sample offset 20 s/),
	).toBeDefined();
	expect(saved).toMatchObject({
		recording: null,
		race: null,
		stages: [{ observations: [{ sample_offset_s: 20, value: 3.1 }] }],
	});
});
