import { useEffect, useState } from "react";
import * as styles from "@/App.styles";
import { checkHealth, type HealthResult } from "@/api/health";
import { Title } from "@/Title";

type Status = "checking" | HealthResult;

const feedback: Record<Status, { message: string; action: string }> = {
	checking: { message: "Checking local API…", action: "Checking…" },
	available: { message: "Local API responded.", action: "Check again" },
	unavailable: {
		message: "Couldn’t reach the local API. Check the backend and try again.",
		action: "Retry",
	},
	unexpected: {
		message: "Unexpected response from the local API.",
		action: "Retry",
	},
};

export function App() {
	const [status, setStatus] = useState<Status>("checking");
	const checking = status === "checking";

	useEffect(() => {
		if (!checking) return;
		const request = new AbortController();
		checkHealth(request.signal).then((result) => {
			if (!request.signal.aborted) setStatus(result);
		});
		return () => request.abort();
	}, [checking]);

	return (
		<main className={styles.page}>
			<Title />
			<p role="status">{feedback[status].message}</p>
			<button
				className={styles.action}
				type="button"
				aria-disabled={checking}
				onClick={() => {
					if (!checking) setStatus("checking");
				}}
			>
				{feedback[status].action}
			</button>
		</main>
	);
}
