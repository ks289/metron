export type HealthResult = "available" | "unavailable" | "unexpected";

function isHealthy(body: unknown): boolean {
	return (
		typeof body === "object" &&
		body !== null &&
		"service" in body &&
		body.service === "metron" &&
		"status" in body &&
		body.status === "ok"
	);
}

export async function checkHealth(signal: AbortSignal): Promise<HealthResult> {
	const timeout = new AbortController();
	const timer = setTimeout(() => timeout.abort(), 5000);
	try {
		const response = await fetch("/api/v1/health", {
			signal: AbortSignal.any([signal, timeout.signal]),
			cache: "no-store",
			redirect: "error",
		});
		if (response.status !== 200) return "unavailable";
		const type = response.headers.get("content-type")?.split(";")[0].trim();
		if (type !== "application/json") return "unexpected";
		return isHealthy(await response.json()) ? "available" : "unexpected";
	} catch (error) {
		return error instanceof SyntaxError ? "unexpected" : "unavailable";
	} finally {
		clearTimeout(timer);
	}
}
