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
		.mockResolvedValue(Response.json({ service: "metron", status: "ok" }));
	await import("@/main");
	await vi.waitFor(() =>
		expect(root.textContent).toContain("Local API responded."),
	);
	expect(fetch).toHaveBeenCalledTimes(1);
});
