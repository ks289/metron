import { useEffect, useState } from "react";

type State<T> =
	| { phase: "loading" }
	| { phase: "ready"; data: T }
	| { phase: "failed"; error: unknown };

export function useRequest<T>(load: (signal: AbortSignal) => Promise<T>) {
	const [result, setResult] = useState<{
		load: typeof load;
		state: State<T>;
	}>();
	useEffect(() => {
		const controller = new AbortController();
		load(controller.signal).then(
			(data) => {
				if (!controller.signal.aborted)
					setResult({ load, state: { phase: "ready", data } });
			},
			(error) => {
				if (!controller.signal.aborted)
					setResult({ load, state: { phase: "failed", error } });
			},
		);
		return () => controller.abort();
	}, [load]);
	return result?.load === load ? result.state : ({ phase: "loading" } as const);
}
