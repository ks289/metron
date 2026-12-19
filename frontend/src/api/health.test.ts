import { afterEach, expect, test, vi } from "vitest";
import { checkHealth } from "./health";

afterEach(() => {
	vi.unstubAllGlobals();
	vi.useRealTimers();
});

test("requests the local API and accepts extra fields", async () => {
	const fetch = vi
		.fn()
		.mockResolvedValue(
			Response.json({ service: "metron", status: "ok", extra: true }),
		);
	vi.stubGlobal("fetch", fetch);
	expect(await checkHealth(new AbortController().signal)).toBe("available");
	expect(fetch).toHaveBeenCalledWith(
		"/api/v1/health",
		expect.objectContaining({ cache: "no-store" }),
	);
});

test.each([
	Response.json({ service: "other", status: "ok" }),
	Response.json({ service: "metron", status: "error" }),
	Response.json({ service: "metron" }),
	Response.json({ status: "ok" }),
	Response.json(42),
	new Response(JSON.stringify({ service: "metron", status: "ok" })),
	Response.json(null),
	new Response("<html>"),
	new Response("{", { headers: { "Content-Type": "application/json" } }),
])("rejects an unexpected response %#", async (response) => {
	vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
	expect(await checkHealth(new AbortController().signal)).toBe("unexpected");
});

test.each([204, 404, 503])("handles HTTP %i", async (status) => {
	vi.stubGlobal(
		"fetch",
		vi.fn().mockResolvedValue(new Response(null, { status })),
	);
	expect(await checkHealth(new AbortController().signal)).toBe("unavailable");
});

test("handles a connection failure", async () => {
	vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
	expect(await checkHealth(new AbortController().signal)).toBe("unavailable");
});

test.each(["timeout", "unmount"])(
	"aborts a pending request on %s",
	async (reason) => {
		vi.useFakeTimers();
		vi.stubGlobal(
			"fetch",
			(_url: string, { signal }: RequestInit) =>
				new Promise((_resolve, reject) => {
					signal?.addEventListener("abort", () => reject(signal.reason));
				}),
		);
		const controller = new AbortController();
		const result = checkHealth(controller.signal);
		if (reason === "timeout") {
			vi.advanceTimersByTime(4999);
			expect(vi.getTimerCount()).toBe(1);
			vi.advanceTimersByTime(1);
			expect(vi.getTimerCount()).toBe(0);
		} else controller.abort();
		expect(await result).toBe("unavailable");
		expect(vi.getTimerCount()).toBe(0);
	},
);
