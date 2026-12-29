import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import * as groupingStyles from "@/ActivityList.styles";
import * as styles from "@/App.styles";
import {
	getPage,
	getSessions,
	type Recording,
	type SessionIndex,
	type SessionRole,
} from "@/api/explorer";
import { distance, duration } from "@/format";
import { roleLabel } from "@/SessionEditor";
import { useRequest } from "@/useRequest";

type Page = Awaited<ReturnType<typeof getPage>>;
type Entry = { recording: Recording; cursor: string | null };
type TimelineRow =
	| { entry: Entry }
	| {
			group: SessionIndex;
			children: Entry[];
			cursor: string | null;
	  };
const noSessions: SessionIndex[] = [];

function timeline(
	rows: Entry[],
	sessions: SessionIndex[],
	filtered: boolean,
): TimelineRow[] {
	const byRecording = new Map<string, SessionIndex>();
	for (const session of sessions) {
		if (session.recordings.length > 1)
			for (const recording of session.recordings)
				byRecording.set(recording.id, session);
	}
	const visible = new Map(rows.map((entry) => [entry.recording.id, entry]));
	const shown = new Set<string>();
	return rows.flatMap<TimelineRow>((entry) => {
		const group = byRecording.get(entry.recording.id);
		if (!group) return [{ entry }];
		if (shown.has(group.id)) return [];
		shown.add(group.id);
		const children = group.recordings.flatMap((recording) => {
			const match = visible.get(recording.id);
			return match
				? [match]
				: filtered
					? []
					: [{ recording, cursor: entry.cursor }];
		});
		return [{ group, children, cursor: entry.cursor }];
	});
}

function activityLink(
	id: string,
	search: string,
	entryCursor: string | null,
	grouped = false,
) {
	const back = new URLSearchParams(search);
	if (entryCursor) back.set("cursor", entryCursor);
	else back.delete("cursor");
	back.set("focus", grouped ? `session-${id}` : id);
	const query = new URLSearchParams({ back: back.toString() });
	if (grouped) query.set("view", "session");
	return `/activities/${encodeURIComponent(id)}?${query}`;
}

function activityFilters(search: string) {
	const params = new URLSearchParams(search);
	params.delete("training");
	return params;
}

function recordingDate(r: Recording) {
	return r.local_date ?? `${r.start_at_utc.slice(0, 10)} UTC`;
}

function RecordingRow({
	entry,
	search,
	role,
	nested = false,
	focusRef,
}: {
	entry: Entry;
	search: string;
	role?: SessionRole;
	nested?: boolean;
	focusRef?: (anchor: HTMLAnchorElement | null) => void;
}) {
	const { recording: r, cursor } = entry;
	return (
		<tr className="hover:bg-panel" id={nested ? `part-${r.id}` : undefined}>
			<td
				className={`${styles.cell} ${nested ? groupingStyles.childCell : ""}`}
			>
				{role && (
					<span className="block text-xs text-muted">{roleLabel(role)}</span>
				)}
				<a
					ref={focusRef}
					className={groupingStyles.rowLink}
					href={activityLink(r.id, search, cursor)}
				>
					{r.title}
				</a>
			</td>
			<td className={`${styles.cell} whitespace-nowrap`}>{recordingDate(r)}</td>
			<td className={styles.cell}>{distance(r.distance_m)}</td>
			<td className={styles.cell}>{duration(r.timer_duration_s)}</td>
		</tr>
	);
}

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
	const training = query.get("training");
	const filterSearch = activityFilters(search).toString();
	const first = query.get("first") ?? "";
	const last = query.get("last") ?? "";
	const backwards = Boolean(first && last && first > last);
	const result = useRequest(
		useCallback(
			(signal) =>
				backwards ? Promise.resolve(null) : getPage(filterSearch, signal),
			[backwards, filterSearch],
		),
	);
	const groups = useRequest(getSessions);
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
			{training && (
				<a
					className={groupingStyles.backLink}
					href={`/training?${new URLSearchParams(training)}#training-trends`}
				>
					Back to Training trends
				</a>
			)}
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
				<a
					className="p-2 text-sm text-accent underline"
					href={training ? `/?${new URLSearchParams({ training })}` : "/"}
				>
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
					groups={groups}
					filtered={Boolean(
						first ||
							last ||
							chosenPurpose ||
							(query.get("environment") && query.get("environment") !== "all"),
					)}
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
	groups,
	filtered,
}: {
	search: string;
	focus: string | null;
	dated: boolean;
	result: ReturnType<typeof useRequest<Page | null>>;
	groups: ReturnType<typeof useRequest<SessionIndex[]>>;
	filtered: boolean;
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
				<PagedRows
					initial={result.data}
					search={search}
					focus={focus}
					sessions={groups.phase === "ready" ? groups.data : noSessions}
					filtered={filtered}
				/>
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
	sessions,
	filtered,
}: {
	initial: Page;
	search: string;
	focus: string | null;
	sessions: SessionIndex[];
	filtered: boolean;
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
	const [expanded, setExpanded] = useState<Record<string, boolean>>({});

	const recoverFocus = useCallback(
		(anchor: HTMLAnchorElement | null) => anchor?.focus(),
		[],
	);

	useEffect(
		() => () => {
			inFlight.current?.abort();
			inFlight.current = null;
		},
		[],
	);

	const loadMore = useCallback(async () => {
		const next = cursor.current;
		if (!next || inFlight.current) return;
		const controller = new AbortController();
		inFlight.current = controller;
		setStatus("loading");
		const params = activityFilters(search);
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
						{timeline(rows, sessions, filtered).map((item) => {
							if ("entry" in item)
								return (
									<RecordingRow
										key={item.entry.recording.id}
										entry={item.entry}
										search={search}
										focusRef={
											focus === item.entry.recording.id
												? recoverFocus
												: undefined
										}
									/>
								);
							const { group, children, cursor: pageCursor } = item;
							const open =
								expanded[group.id] ??
								(filtered ||
									children.some((child) => child.recording.id === focus));
							const title = group.gaps_s
								? "Treadmill session"
								: "Grouped session";
							const anchor = group.recordings.find(
								(recording) => recording.id === group.id,
							);
							const day = anchor ? recordingDate(anchor) : "";
							return (
								<Fragment key={group.id}>
									<tr className={groupingStyles.groupRow}>
										<td className={styles.cell}>
											<div className="flex items-center gap-3">
												<button
													type="button"
													className={groupingStyles.groupButton}
													aria-expanded={open}
													aria-controls={
														open
															? children
																	.map(
																		({ recording }) => `part-${recording.id}`,
																	)
																	.join(" ")
															: undefined
													}
													aria-label={`${open ? "Hide" : "Show"} recordings for ${title} ${day}`}
													onClick={() =>
														setExpanded((current) => ({
															...current,
															[group.id]: !open,
														}))
													}
												>
													<span aria-hidden="true">{open ? "▾" : "▸"}</span>
												</button>
												<div>
													<a
														ref={
															focus === `session-${group.id}`
																? recoverFocus
																: undefined
														}
														className={groupingStyles.rowLink}
														href={activityLink(
															group.id,
															search,
															pageCursor,
															true,
														)}
													>
														{title}
													</a>
													<span className="block text-xs text-muted">
														{children.length < group.recordings.length
															? `${children.length} of ${group.recordings.length}`
															: group.recordings.length}{" "}
														recordings
													</span>
												</div>
											</div>
										</td>
										<td className={`${styles.cell} whitespace-nowrap`}>
											{day}
										</td>
										<td className={styles.cell}>
											{distance(group.whole_distance_m ?? null)}
											{filtered && (
												<span className="block text-xs text-muted">
													Whole session
												</span>
											)}
										</td>
										<td className={styles.cell}>
											{duration(group.whole_timer_s ?? null)}
										</td>
									</tr>
									{open &&
										children.map((child) => (
											<RecordingRow
												key={child.recording.id}
												entry={child}
												search={search}
												nested
												role={group.roles?.[child.recording.id]}
												focusRef={
													focus === child.recording.id
														? recoverFocus
														: undefined
												}
											/>
										))}
								</Fragment>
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
						: `${rows.length} recordings loaded`}
				</p>
			</div>
		</>
	);
}
