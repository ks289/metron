// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { checkHealth } from "@/api/health";
import { StatusPage as App } from "@/Status";

vi.mock("@/api/health", () => ({ checkHealth: vi.fn() }));

afterEach(() => {
	cleanup();
	vi.resetAllMocks();
});

test.each([
	["unavailable", /couldn’t reach/i],
	["unexpected", /unexpected response/i],
] as const)(
	"recovers from %s without overlapping requests",
	async (result, message) => {
		vi.mocked(checkHealth)
			.mockResolvedValueOnce(result)
			.mockResolvedValueOnce("available");
		render(<App />);
		expect(screen.getByRole("heading").textContent).toBe("Metron");
		const button = screen.getByRole("button");
		expect(button.getAttribute("aria-disabled")).toBe("true");
		fireEvent.click(button);
		expect(checkHealth).toHaveBeenCalledTimes(1);
		await screen.findByText(message);
		expect(button.textContent).toBe("Retry");
		button.focus();
		fireEvent.click(button);
		await screen.findByText("Local API responded.");
		expect(screen.getByRole("status").textContent).toBe("Local API responded.");
		expect(document.activeElement).toBe(button);
		expect(button.textContent).toBe("Check again");
	},
);

test("unmount cancels the current request", async () => {
	vi.mocked(checkHealth).mockResolvedValueOnce("available");
	const { unmount } = render(<App />);
	const [signal] = vi.mocked(checkHealth).mock.calls[0];
	unmount();
	expect(signal.aborted).toBe(true);
});
