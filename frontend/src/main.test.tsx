// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";

afterEach(() => {
	document.body.replaceChildren();
	vi.resetModules();
	vi.restoreAllMocks();
});

test("fails clearly when the host page lacks a root", async () => {
	await expect(import("@/main")).rejects.toThrow("Missing root element");
});

test("mounts the application into the host page", async () => {
	const root = document.createElement("div");
	root.id = "root";
	document.body.append(root);
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (url) =>
			Response.json(
				String(url).endsWith("/sessions")
					? []
					: { items: [], next_cursor: null, undated: 0 },
			),
		);

	await import("@/main");
	await vi.waitFor(() =>
		expect(root.textContent).toContain("No recordings match these filters."),
	);
	expect(fetch.mock.calls.map(([url]) => url)).toEqual([
		"/api/v1/activities?",
		"/api/v1/sessions",
	]);
});
