// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ActivityNotes } from "@/ActivityNotes";

const initial = {
	revision: 0,
	saved_at: null,
	note: null,
	purpose: null,
	rpe: null,
};
const garmin = {
	description: "Garmin original",
	connectEffort: 70,
	fitEffort: 6,
};
const id = "00000000-0000-0000-0000-000000000001";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("appends a local note, overrides effort and restores a previous revision into a draft", async () => {
	const saved = {
		...initial,
		revision: 1,
		saved_at: "2026-01-01T12:00:00Z",
		note: "Felt good",
		purpose: "Tempo",
		rpe: 8,
	};
	const old = { ...saved, note: "Earlier", rpe: 6 };
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (path, init) => {
			if (String(path).includes("/history"))
				return Response.json({ items: [old], next_before: null });
			return Response.json(init?.method === "PUT" ? saved : initial);
		});
	render(
		<ActivityNotes
			id={id}
			garmin={garmin}
			purposeOptions={["Easy", "Tempo"]}
		/>,
	);
	fireEvent.click(
		await screen.findByRole("button", { name: "Edit notes and effort" }),
	);
	expect(screen.getByText("Garmin original")).toBeDefined();
	expect(screen.getByText(/Garmin effort code 70/)).toBeDefined();
	expect(screen.getByText(/Garmin FIT effort code 6/)).toBeDefined();
	const note = screen.getByRole("textbox", {
		name: "Append to Garmin description",
	});
	expect(document.activeElement).toBe(note);
	fireEvent.change(note, { target: { value: "Felt good" } });
	fireEvent.change(screen.getByRole("combobox", { name: "Intended purpose" }), {
		target: { value: "Tempo" },
	});
	const effort = screen.getByRole("spinbutton", {
		name: "Override effort (1–10)",
	});
	effort.focus();
	fireEvent.change(effort, { target: { value: "8" } });
	expect(document.activeElement).toBe(effort);
	fireEvent.click(screen.getByRole("button", { name: "Save" }));
	await screen.findByText("Notes saved.");
	expect(screen.getByText("8/10 · Your override")).toBeDefined();
	expect(screen.getByText("Garmin original")).toBeDefined();
	expect(screen.getByText(/Garmin effort code 70/)).toBeDefined();
	expect(
		fetch.mock.calls.find(([, init]) => init?.method === "PUT")?.[1]?.body,
	).toBe(
		JSON.stringify({
			note: "Felt good",
			purpose: "Tempo",
			rpe: 8,
			expected_revision: 0,
		}),
	);
	fireEvent.click(screen.getByRole("button", { name: "Revision history" }));
	fireEvent.click(
		await screen.findByRole("button", { name: "Use revision 1 as draft" }),
	);
	expect(
		(
			screen.getByRole("textbox", {
				name: "Append to Garmin description",
			}) as HTMLTextAreaElement
		).value,
	).toBe("Earlier");
	fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
	expect(screen.getByText("8/10 · Your override")).toBeDefined();
});

test("retains a draft after a conflict or failed save and clears a local override", async () => {
	const saved = { ...initial, revision: 1, note: "Newer elsewhere", rpe: 7 };
	const responses = [
		Response.json(
			{ detail: "annotation_conflict", current: saved },
			{ status: 409 },
		),
		Response.json(
			{ detail: "annotation_storage_unavailable" },
			{ status: 503 },
		),
		Response.json({ ...saved, revision: 2, note: "My draft", rpe: null }),
	];
	vi.spyOn(globalThis, "fetch").mockImplementation(async (_path, init) => {
		if (init?.method !== "PUT") return Response.json(initial);
		return responses.shift() ?? Response.json({}, { status: 500 });
	});
	render(
		<ActivityNotes
			id={id}
			garmin={garmin}
			purposeOptions={["Easy", "Tempo"]}
		/>,
	);
	fireEvent.click(
		await screen.findByRole("button", { name: "Edit notes and effort" }),
	);
	const note = screen.getByRole("textbox", {
		name: "Append to Garmin description",
	}) as HTMLTextAreaElement;
	fireEvent.change(note, { target: { value: "My draft" } });
	fireEvent.click(screen.getByRole("button", { name: "Save" }));
	await screen.findByRole("alert");
	expect(note.value).toBe("My draft");
	expect(screen.getByText("Newer elsewhere")).toBeDefined();
	expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
	fireEvent.click(screen.getByRole("button", { name: "Keep my draft" }));
	fireEvent.click(screen.getByRole("button", { name: "Save" }));
	await screen.findByText(/couldn’t save/i);
	expect(note.value).toBe("My draft");
	fireEvent.click(screen.getByRole("button", { name: "Save" }));
	await screen.findByText("Notes saved.");
	expect(screen.getByText(/Garmin effort code 70/)).toBeDefined();
	expect(screen.getByText("My draft")).toBeDefined();
});
