import { useCallback, useState } from "react";
import { action } from "@/App.styles";
import {
	ExplorerError,
	getResultHistory,
	getResults,
	type PerformanceResult,
} from "@/api/explorer";
import { BaselineTracking } from "@/BaselineTracking";
import * as styles from "@/Performance.styles";
import { PerformanceComparison } from "@/PerformanceComparison";
import {
	type EditResult,
	PerformanceResultForm,
} from "@/PerformanceResultForm";
import {
	draftFor,
	LADDER,
	resultLabel,
	resultTime,
	timingLabel,
} from "@/performanceFormat";
import { RaceDiscovery, SpeedLadder } from "@/SpeedLadder";
import { useRequest } from "@/useRequest";

function newResult(params = new URLSearchParams()): EditResult {
	const source = params.get("activity");
	const day = params.get("date") ?? "";
	return {
		id: crypto.randomUUID(),
		revision: 0,
		draft: {
			event_name: "",
			event_day: /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : "",
			kind: "race",
			metres: "",
			finish: "",
			timing: "unknown",
			alternate: "",
			activity_id:
				source && /^[a-f\d]{8}(-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(source)
					? source
					: null,
			reference: null,
			conditions: null,
			notes: null,
			effort: null,
			execution: null,
			tags: null,
			relevance: null,
		},
	};
}

function ResultDetails({ result }: { result: PerformanceResult }) {
	return (
		<>
			<p className={styles.secondary}>
				{result.kind === "race" ? "Race" : "Time trial"} ·{" "}
				{timingLabel(result.timing)} · Athlete-entered
			</p>
			<p className={styles.secondary}>
				{[
					result.relevance ?? "Unreviewed",
					result.effort,
					result.execution && `Execution ${result.execution}/5`,
					...(result.tags ?? []),
				]
					.filter(Boolean)
					.join(" · ")}
			</p>
			{result.other_official_ms !== null && (
				<p>
					{result.timing === "chip" ? "Gun time" : "Chip time"} ·{" "}
					{resultTime(result.other_official_ms)}
				</p>
			)}
			{result.activity_id && (
				<a
					href={`/activities/${result.activity_id}`}
					className="text-sm underline"
				>
					Linked recording
				</a>
			)}
			{result.reference && (
				<p className="wrap-anywhere">Result reference · {result.reference}</p>
			)}
			{result.conditions && (
				<p className="wrap-anywhere whitespace-pre-wrap">
					Course and conditions · {result.conditions}
				</p>
			)}
			{result.notes && (
				<p className="wrap-anywhere whitespace-pre-wrap">
					Execution notes · {result.notes}
				</p>
			)}
		</>
	);
}

function History({ result }: { result: PerformanceResult }) {
	const [before, setBefore] = useState<number | null>(null);
	const data = useRequest(
		useCallback(
			(signal) => getResultHistory(result.result_id, before, signal),
			[result.result_id, before],
		),
	);
	if (data.phase === "loading") return <p role="status">Loading revisions…</p>;
	if (data.phase === "failed")
		return <p role="alert">Couldn’t load the revision history.</p>;
	return (
		<div className="space-y-2 rounded-md bg-panel p-3">
			<h3 className="font-medium">Revision history</h3>
			<ol className="space-y-3">
				{data.data.items.map((previous) => (
					<li key={previous.revision}>
						<p className="font-medium">
							Revision {previous.revision} · {resultLabel(previous)}
						</p>
						<p className={styles.secondary}>
							Saved {new Date(previous.saved_at).toLocaleString()}
						</p>
						<ResultDetails result={previous} />
					</li>
				))}
			</ol>
			{before !== null && (
				<button
					className={action}
					type="button"
					onClick={() => setBefore(null)}
				>
					Latest revisions
				</button>
			)}
			{data.data.next_before !== null && (
				<button
					className={action}
					type="button"
					onClick={() => setBefore(data.data.next_before)}
				>
					Older revisions
				</button>
			)}
		</div>
	);
}

function resultsUnavailable(error: unknown) {
	if (error instanceof ExplorerError) {
		if (error.code === "migration_required")
			return "Upgrade the local store to schema v18 and restart Metron, then try again.";
		if (error.status === 404)
			return "The running local API doesn’t provide Performance yet. Restart Metron from the current checkout, then try again.";
	}
	return "Check that the local API and database are available, then try again.";
}

export function Performance() {
	const [edit, setEdit] = useState<EditResult | null>(() => {
		const params = new URLSearchParams(window.location.search);
		return params.has("activity") ? newResult(params) : null;
	});
	const [saved, setSaved] = useState<PerformanceResult[]>([]);
	const [history, setHistory] = useState<string>();
	const [load, setLoad] = useState(() => getResults);
	const request = useRequest(load);
	const byId = new Map(
		(request.phase === "ready" ? request.data.items : []).map((result) => [
			result.result_id,
			result,
		]),
	);
	for (const result of saved) {
		if ((byId.get(result.result_id)?.revision ?? 0) < result.revision)
			byId.set(result.result_id, result);
	}
	const results = Array.from(byId.values()).sort(
		(a, b) =>
			b.event_day.localeCompare(a.event_day) ||
			a.event_name.localeCompare(b.event_name),
	);
	const duplicates = new Map<string, number>();
	const signature = (r: PerformanceResult) =>
		JSON.stringify([
			r.event_day,
			r.event_name.toLowerCase(),
			r.distance_mm,
			r.finish_ms,
		]);
	for (const result of results) {
		const key = signature(result);
		duplicates.set(key, (duplicates.get(key) ?? 0) + 1);
	}

	return (
		<div className="space-y-6">
			<header className="flex flex-wrap items-center justify-between gap-3">
				<div>
					<h1 className="text-3xl font-semibold tracking-tight">Performance</h1>
					<p className="mt-1 text-sm text-muted">Race and time-trial results</p>
				</div>
				{!edit && (
					<button
						className={action}
						type="button"
						onClick={() => setEdit(newResult())}
					>
						Record result
					</button>
				)}
			</header>
			{edit && (
				<PerformanceResultForm
					key={edit.id}
					edit={edit}
					onCancel={() => setEdit(null)}
					onSaved={(result) => {
						setSaved((current) => [
							result,
							...current.filter((row) => row.result_id !== result.result_id),
						]);
						setEdit(null);
					}}
				/>
			)}
			{!edit && <BaselineTracking results={results} />}
			{request.phase === "ready" && !edit && (
				<>
					<SpeedLadder
						onReview={(r) =>
							setEdit({
								id: r.result_id,
								revision: r.revision,
								draft: draftFor(r),
							})
						}
					/>
					<RaceDiscovery
						onChoose={(candidate, match) => {
							const draft = match
								? {
										id: match.result_id,
										revision: match.revision,
										draft: draftFor(match),
									}
								: newResult();
							if (!match)
								Object.assign(draft.draft, {
									event_name: candidate.name.slice(0, 160),
									event_day: candidate.day ?? "",
									kind: candidate.kind,
								});
							draft.draft.activity_id = candidate.activity_id;
							setEdit(draft);
						}}
					/>
				</>
			)}
			<section className="space-y-3" aria-labelledby="actual-results">
				<h2 id="actual-results" className="text-lg font-semibold">
					Saved results
				</h2>
				{request.phase === "loading" && <p role="status">Loading results…</p>}
				{request.phase === "failed" && (
					<div className={styles.feedback}>
						<div role="alert">
							<p className="font-medium">Saved results unavailable</p>
							<p className={styles.secondary}>
								{resultsUnavailable(request.error)}
							</p>
						</div>
						<button
							type="button"
							className={action}
							onClick={() =>
								setLoad(() => (signal: AbortSignal) => getResults(signal))
							}
						>
							Retry
						</button>
					</div>
				)}
				{request.phase === "ready" && request.data.truncated && (
					<p className={styles.secondary}>
						Showing the 200 most recent results and any saved in this view.
					</p>
				)}
				{request.phase === "ready" && results.length === 0 && (
					<div className={styles.feedback} role="status">
						<p className="font-medium">No results recorded yet</p>
						<p className={styles.secondary}>
							Use Record result to add your first race or time trial.
						</p>
					</div>
				)}
				{results.map((result) => (
					<article
						className={`${styles.panel} space-y-2`}
						key={result.result_id}
					>
						<h3 className="font-semibold">{resultLabel(result)}</h3>
						<ResultDetails result={result} />
						{result.timing === "unknown" ? (
							<p className={styles.secondary}>
								Add a known timing basis to use this result in comparisons.
							</p>
						) : (
							!LADDER.some(
								(distance) => result.distance_mm === distance * 1000,
							) && (
								<p className={styles.secondary}>
									Custom distance · eligible as a reference anchor. Actual pace
									gaps require exact ladder distances.
								</p>
							)
						)}
						{(duplicates.get(signature(result)) ?? 0) > 1 && (
							<p className={styles.secondary}>
								Possible duplicate · another entry has the same event, date,
								distance and time.
							</p>
						)}
						<div className="flex flex-wrap gap-2">
							<button
								className={action}
								type="button"
								disabled={edit !== null}
								aria-label={`Edit ${result.event_name}`}
								onClick={() =>
									setEdit({
										id: result.result_id,
										revision: result.revision,
										draft: draftFor(result),
									})
								}
							>
								Edit
							</button>
							<button
								className={action}
								type="button"
								aria-label={`History for ${result.event_name}`}
								aria-expanded={history === result.result_id}
								onClick={() =>
									setHistory(
										history === result.result_id ? undefined : result.result_id,
									)
								}
							>
								History
							</button>
						</div>
						{history === result.result_id && (
							<History key={result.revision} result={result} />
						)}
					</article>
				))}
			</section>
			<PerformanceComparison results={results} />
		</div>
	);
}
