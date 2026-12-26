import { useCallback, useEffect, useRef, useState } from "react";
import * as styles from "@/App.styles";
import { getPage, type Recording } from "@/api/explorer";
import { distance, duration } from "@/format";
import { useRequest } from "@/useRequest";

type Page = Awaited<ReturnType<typeof getPage>>;
type Entry = { recording: Recording; cursor: string | null };

export function ActivityList() {
	const [locationSearch, setLocationSearch] = useState(window.location.search);
	useEffect(() => {
		const restore = () => setLocationSearch(window.location.search);
		window.addEventListener("popstate", restore);
		return () => window.removeEventListener("popstate", restore);
	}, []);
	const query = new URLSearchParams(locationSearch);
	const search = new URLSearchParams(
		[...query].filter(([key, value]) => key !== "focus" && value !== ""),
	).toString();
	const first = query.get("first") ?? "";
	const last = query.get("last") ?? "";
	const backwards = Boolean(first && last && first > last);
	const result = useRequest(
		useCallback(
			(signal) => (backwards ? Promise.resolve(null) : getPage(search, signal)),
			[backwards, search],
		),
	);
	const [purposes, setPurposes] = useState<string[]>([]);
	useEffect(() => {
		if (result.phase === "ready" && result.data?.purpose_options)
			setPurposes(result.data.purpose_options);
	}, [result]);
	const chosenPurpose = query.get("purpose") ?? "";
	const options = [
		...new Set([
			...purposes,
			...(chosenPurpose && chosenPurpose !== "unspecified"
				? [chosenPurpose]
				: []),
		]),
	];
	function change(name: string, value: string) {
		query.delete("cursor");
		query.delete("focus");
		if (value && value !== "all") query.set(name, value);
		else query.delete(name);
		const next = query.size ? `?${query}` : "";
		if (next === locationSearch) return;
		history.pushState(null, "", `/${next}`);
		setLocationSearch(next);
	}

	return (
		<>
			<h1 className="mb-6 text-3xl font-semibold tracking-tight">Activities</h1>
			<div className="mb-5 flex flex-wrap items-end gap-3">
				<label className="grid gap-1 text-sm">
					From
					<input
						className={styles.field}
						name="first"
						type="date"
						value={first}
						aria-invalid={backwards}
						onChange={(event) => change("first", event.target.value)}
					/>
				</label>
				<label className="grid gap-1 text-sm">
					Through
					<input
						className={styles.field}
						name="last"
						type="date"
						value={last}
						aria-invalid={backwards}
						onChange={(event) => change("last", event.target.value)}
					/>
				</label>
				<label className="grid gap-1 text-sm">
					Environment
					<select
						className={styles.field}
						name="environment"
						value={query.get("environment") ?? "all"}
						onChange={(event) => change("environment", event.target.value)}
					>
						<option value="all">All</option>
						<option value="indoor">Indoor</option>
						<option value="outdoor">Outdoor</option>
						<option value="unknown">Unknown</option>
					</select>
				</label>
				<label className="grid gap-1 text-sm">
					Purpose
					<select
						className={styles.field}
						name="purpose"
						value={chosenPurpose}
						onChange={(event) => change("purpose", event.target.value)}
					>
						<option value="">All purposes</option>
						<option value="unspecified">Unspecified</option>
						{options.map((option) => (
							<option key={option}>{option}</option>
						))}
					</select>
				</label>
				<a className="p-2 text-sm text-accent underline" href="/">
					Clear
				</a>
			</div>
			{backwards ? (
				<p role="alert">Choose an end date on or after the start date.</p>
			) : (
				<Results
					key={search}
					search={search}
					focus={query.get("focus")}
					dated={Boolean(first || last)}
					result={result}
				/>
			)}
		</>
	);
}

function Results({
	search,
	focus,
	dated,
	result,
}: {
	search: string;
	focus: string | null;
	dated: boolean;
	result: ReturnType<typeof useRequest<Page | null>>;
}) {
	if (result.phase === "loading")
		return <p role="status">Loading recordings…</p>;
	if (result.phase === "failed")
		return (
			<p role="alert">
				Activities unavailable. Check the filters or local backend and{" "}
				<a className="underline" href={location.href}>
					retry
				</a>
				.
			</p>
		);
	if (!result.data) return null;
	return (
		<>
			{result.data.undated > 0 && dated && (
				<p className="mb-3 text-sm text-muted">
					{result.data.undated} recordings with unknown local dates are
					excluded.
				</p>
			)}
			{result.data.items.length ? (
				<PagedRows initial={result.data} search={search} focus={focus} />
			) : (
				<p role="status">No recordings match these filters.</p>
			)}
		</>
	);
}

function PagedRows({
	initial,
	search,
	focus,
}: {
	initial: Page;
	search: string;
	focus: string | null;
}) {
	const origin = new URLSearchParams(search).get("cursor");
	const [rows, setRows] = useState<Entry[]>(() =>
		initial.items.map((recording) => ({ recording, cursor: origin })),
	);
	const [status, setStatus] = useState<"idle" | "loading" | "failed" | "done">(
		initial.next_cursor ? "idle" : "done",
	);
	const cursor = useRef(initial.next_cursor);
	const inFlight = useRef<AbortController | null>(null);
	const sentinel = useRef<HTMLButtonElement>(null);

	useEffect(() => {
		if (focus) document.getElementById(`recording-${focus}`)?.focus();
		return () => {
			inFlight.current?.abort();
			inFlight.current = null;
		};
	}, [focus]);

	const loadMore = useCallback(async () => {
		const next = cursor.current;
		if (!next || inFlight.current) return;
		const controller = new AbortController();
		inFlight.current = controller;
		setStatus("loading");
		const params = new URLSearchParams(search);
		params.set("cursor", next);
		try {
			const page = await getPage(params.toString(), controller.signal);
			if (controller.signal.aborted) return;
			setRows((previous) => {
				const known = new Set(previous.map((entry) => entry.recording.id));
				return previous.concat(
					page.items
						.filter((recording) => !known.has(recording.id))
						.map((recording) => ({ recording, cursor: next })),
				);
			});
			cursor.current = page.next_cursor === next ? null : page.next_cursor;
			setStatus(cursor.current ? "idle" : "done");
		} catch {
			if (!controller.signal.aborted) setStatus("failed");
		} finally {
			if (inFlight.current === controller) inFlight.current = null;
		}
	}, [search]);

	useEffect(() => {
		if (
			!sentinel.current ||
			status !== "idle" ||
			typeof IntersectionObserver === "undefined"
		)
			return;
		const observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting)) void loadMore();
			},
			{ rootMargin: "160px" },
		);
		observer.observe(sentinel.current);
		return () => observer.disconnect();
	}, [loadMore, status]);

	const first = new URLSearchParams(search);
	first.delete("cursor");
	return (
		<>
			{origin && (
				<a className={`${styles.action} mb-3`} href={`/?${first}`}>
					Start of results
				</a>
			)}
			<div className="overflow-x-auto rounded-lg border border-line">
				<table className={styles.table}>
					<thead className="bg-panel text-muted">
						<tr>
							{["Recording", "Date", "Distance", "Timer"].map((label) => (
								<th className={styles.cell} scope="col" key={label}>
									{label}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{rows.map(({ recording: r, cursor: pageCursor }) => {
							const back = new URLSearchParams(search);
							if (pageCursor) back.set("cursor", pageCursor);
							back.set("focus", r.id);
							const target = new URLSearchParams({ back: back.toString() });
							return (
								<tr className="hover:bg-panel" key={r.id}>
									<td className={styles.cell}>
										<a
											id={`recording-${r.id}`}
											className="font-medium text-accent hover:underline"
											href={`/activities/${encodeURIComponent(r.id)}?${target}`}
										>
											{r.title}
										</a>
									</td>
									<td className={`${styles.cell} whitespace-nowrap`}>
										{r.local_date ?? `${r.start_at_utc.slice(0, 10)} UTC`}
									</td>
									<td className={styles.cell}>{distance(r.distance_m)}</td>
									<td className={styles.cell}>
										{duration(r.timer_duration_s)}
									</td>
								</tr>
							);
						})}
					</tbody>
				</table>
			</div>
			<div className="mt-4 flex flex-wrap items-center gap-3">
				{(initial.next_cursor || status !== "done") && (
					<button
						type="button"
						ref={sentinel}
						className={styles.action}
						aria-disabled={status === "loading" || status === "done"}
						onClick={() => void loadMore()}
					>
						{
							{
								idle: "Load more",
								loading: "Loading more…",
								failed: "Retry loading more",
								done: "All results loaded",
							}[status]
						}
					</button>
				)}
				<p className="text-sm text-muted" role="status">
					{status === "failed"
						? "Couldn’t load more recordings."
						: `${rows.length} recordings shown`}
				</p>
			</div>
		</>
	);
}
