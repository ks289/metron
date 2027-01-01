import { useCallback, useRef, useState } from "react";
import { action, field } from "@/App.styles";
import {
	type BaselinePlan,
	type BaselineSnapshot,
	ExplorerError,
	getBaselines,
	type PerformanceResult,
	saveBaseline,
	scoreBaseline,
} from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { duration, localDate } from "@/format";
import * as styles from "@/Performance.styles";
import {
	distanceName,
	LADDER,
	parseFinish,
	resultLabel,
	resultTime,
} from "@/performanceFormat";
import { useRequest } from "@/useRequest";

const labels = {
	exact_distance: "Previous exact-distance result",
	fixed_reference: "Fixed Riegel reference",
};
const signed = (n: number) => `${n > 0 ? "+" : ""}${n.toFixed(1)}`;

function SnapshotCard({
	snapshot,
	results,
	onSaved,
}: {
	snapshot: BaselineSnapshot;
	results: PerformanceResult[];
	onSaved: (snapshot: BaselineSnapshot) => void;
}) {
	const [pending, setPending] = useState(false);
	const [notice, setNotice] = useState("");
	const [failure, setFailure] = useState(false);
	const choices = results.filter(
		(r) =>
			r.event_day === snapshot.event_day &&
			r.distance_mm === snapshot.distance_mm &&
			r.kind === "race" &&
			(r.timing === "chip" || r.timing === "gun") &&
			r.effort &&
			r.relevance,
	);
	const latest = snapshot.comparisons[0];
	return (
		<article className={`${styles.panel} space-y-3`}>
			<h3 className="font-semibold">
				{snapshot.event_day} · {distanceName(snapshot.distance_mm / 1000)}
			</h3>
			<p className={styles.secondary}>
				Saved {snapshot.saved_day} · {snapshot.timezone} ·{" "}
				{Math.round(
					(Date.parse(snapshot.event_day) - Date.parse(snapshot.saved_day)) /
						86400000,
				)}{" "}
				days before race · {snapshot.method}
				{snapshot.goal_ms !== null && ` · Goal ${resultTime(snapshot.goal_ms)}`}
			</p>
			<dl className="space-y-2">
				{Object.entries(labels).map(([kind, label]) => {
					const estimate = snapshot.baselines.find((b) => b.kind === kind);
					return (
						<div key={kind}>
							<dt className="font-medium">{label}</dt>
							<dd>
								{estimate ? (
									<>
										{duration(estimate.time_s)} · {duration(estimate.pace_s_km)}
										/km
										<p className={styles.secondary}>
											{resultLabel(estimate.source)} · revision{" "}
											{estimate.source.revision}
											{" · "}
											{estimate.source_age_days} days old when saved
											{estimate.source.activity_id && (
												<>
													{" "}
													·{" "}
													<a
														className={styles.link}
														href={`/activities/${estimate.source.activity_id}`}
													>
														Open source activity
													</a>
												</>
											)}
										</p>
										{estimate.goal_gap_s !== null &&
											estimate.goal_gap_s_km !== null && (
												<p className={styles.secondary}>
													Baseline minus goal · {signed(estimate.goal_gap_s)} s
													· {signed(estimate.goal_gap_s_km)} s/km
												</p>
											)}
									</>
								) : (
									"No eligible result when saved."
								)}
							</dd>
						</div>
					);
				})}
			</dl>
			{choices.length > 0 ? (
				<form
					className="flex flex-wrap items-end gap-3"
					onSubmit={async (event) => {
						event.preventDefault();
						const value = new FormData(event.currentTarget).get("result");
						const outcome = choices.find((r) => r.result_id === value);
						if (!outcome || pending) return;
						setPending(true);
						setNotice("");
						setFailure(false);
						try {
							onSaved(
								await scoreBaseline(
									snapshot,
									outcome,
									new AbortController().signal,
								),
							);
							setNotice("Outcome comparison saved.");
						} catch (error) {
							setFailure(true);
							setNotice(
								error instanceof ExplorerError && error.status === 409
									? "This comparison or result changed. Refresh the page and choose the result again."
									: "Could not save the outcome comparison.",
							);
						} finally {
							setPending(false);
						}
					}}
				>
					<label className={styles.input}>
						Reviewed race result
						<select
							name="result"
							className={field}
							required
							defaultValue={latest?.result.result_id ?? ""}
						>
							<option value="">Choose a matching result</option>
							{choices.map((r) => (
								<option key={r.result_id} value={r.result_id}>
									{resultLabel(r)} · revision {r.revision}
								</option>
							))}
						</select>
					</label>
					<button className={action} type="submit" disabled={pending}>
						Compare finish
					</button>
				</form>
			) : (
				<p className={styles.secondary}>
					To compare a finish, save a reviewed race result with chip or gun
					timing at this date and distance.
				</p>
			)}
			{notice && <p role={failure ? "alert" : "status"}>{notice}</p>}
			{snapshot.comparisons.map((comparison) => (
				<details
					key={comparison.revision}
					open={comparison.revision === latest?.revision}
				>
					<summary>
						{comparison.revision === latest?.revision
							? "Latest comparison"
							: "Earlier comparison"}{" "}
						· {resultTime(comparison.result.finish_ms)} · result revision{" "}
						{comparison.result.revision}
					</summary>
					<p>
						{resultLabel(comparison.result)} · {comparison.result.effort} ·{" "}
						{comparison.result.relevance}
					</p>
					{comparison.result.conditions && (
						<p className={styles.secondary}>{comparison.result.conditions}</p>
					)}
					{comparison.errors.length > 0 ? (
						<div className={styles.tableFrame}>
							<table className={styles.table} aria-label="Post-race comparison">
								<thead>
									<tr>
										<th>Baseline</th>
										<th>Actual minus baseline (s)</th>
										<th>Absolute error (s)</th>
										<th>Pace error (s/km)</th>
									</tr>
								</thead>
								<tbody>
									{comparison.errors.map((error) => (
										<tr key={error.kind}>
											<th scope="row">{labels[error.kind]}</th>
											<td>{signed(error.signed_s)}</td>
											<td>{error.absolute_s.toFixed(1)}</td>
											<td>{signed(error.signed_s_km)}</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					) : (
						<p>No eligible baseline was available when saved.</p>
					)}
				</details>
			))}
		</article>
	);
}

function BaselinePanel({ results }: { results: PerformanceResult[] }) {
	const [offset, setOffset] = useState(0);
	const [retry, setRetry] = useState(0);
	const [pending, setPending] = useState(false);
	const [feedback, setFeedback] = useState("");
	const [feedbackError, setFeedbackError] = useState(false);
	const [updated, setUpdated] = useState<Record<string, BaselineSnapshot>>({});
	const pendingIdentity = useRef<{ fingerprint: string; id: string }>(
		undefined,
	);
	const request = useRequest(
		useCallback(
			(signal) => {
				void retry;
				return getBaselines(offset, signal);
			},
			[offset, retry],
		),
	);
	const tomorrow = new Date();
	tomorrow.setDate(tomorrow.getDate() + 1);
	return (
		<div className="space-y-4">
			<p className={styles.secondary}>
				Save a reference before race day, then link the reviewed finish
				afterwards.{" "}
				<CalculationInfo name="Baseline comparisons">
					The two baselines use the latest representative maximal exact-distance
					finish and fixed Riegel (exponent 1.06) from the nearest eligible race
					distance. Goal gaps are baseline minus goal. Post-race errors are
					actual minus baseline. Positive means slower.
				</CalculationInfo>
			</p>
			<form
				className="flex flex-wrap items-end gap-3"
				onSubmit={async (event) => {
					event.preventDefault();
					if (pending) return;
					const data = new FormData(event.currentTarget);
					const goal = String(data.get("goal") ?? "").trim();
					const goal_ms = goal ? parseFinish(goal) : null;
					if (goal && goal_ms === null) {
						setFeedbackError(true);
						setFeedback("Enter a valid goal time in m:ss or h:mm:ss.");
						return;
					}
					const plan: BaselinePlan = {
						event_day: String(data.get("day")),
						distance_mm: Number(data.get("distance")) * 1000,
						goal_ms,
						timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
					};
					const fingerprint = JSON.stringify(plan);
					const id =
						pendingIdentity.current?.fingerprint === fingerprint
							? pendingIdentity.current.id
							: crypto.randomUUID();
					pendingIdentity.current = { fingerprint, id };
					setPending(true);
					setFeedback("");
					setFeedbackError(false);
					try {
						await saveBaseline(id, plan, new AbortController().signal);
						pendingIdentity.current = undefined;
						setOffset(0);
						setRetry((n) => n + 1);
						setFeedback("Baseline comparison saved.");
					} catch (error) {
						setFeedbackError(true);
						setFeedback(
							error instanceof ExplorerError &&
								error.code === "baseline_requires_future_event"
								? "Choose a race date after today."
								: "Could not save the baseline comparison. Try again.",
						);
					} finally {
						setPending(false);
					}
				}}
			>
				<label className={styles.input}>
					Upcoming race date
					<input
						className={field}
						name="day"
						type="date"
						min={localDate(tomorrow)}
						required
					/>
				</label>
				<label className={styles.input}>
					Baseline distance
					<select className={field} name="distance" defaultValue="42195">
						{LADDER.map((d) => (
							<option key={d} value={d}>
								{distanceName(d)}
							</option>
						))}
					</select>
				</label>
				<label className={styles.input}>
					Optional goal time
					<input className={field} name="goal" placeholder="3:00:00" />
				</label>
				<button type="submit" className={action} disabled={pending}>
					Save baseline comparison
				</button>
			</form>
			{feedback && <p role={feedbackError ? "alert" : "status"}>{feedback}</p>}
			{request.phase === "loading" && (
				<p role="status">Loading baseline history…</p>
			)}
			{request.phase === "failed" && (
				<p role="status">
					Baseline history unavailable.{" "}
					<button
						className={styles.link}
						type="button"
						onClick={() => setRetry((n) => n + 1)}
					>
						Retry
					</button>
				</p>
			)}
			{request.phase === "ready" && (
				<>
					{request.data.items.length === 0 && (
						<p>No baseline comparisons saved.</p>
					)}
					{request.data.items.map((snapshot) => (
						<SnapshotCard
							key={snapshot.snapshot_id}
							snapshot={updated[snapshot.snapshot_id] ?? snapshot}
							results={results}
							onSaved={(updatedSnapshot) =>
								setUpdated((rows) => ({
									...rows,
									[snapshot.snapshot_id]: updatedSnapshot,
								}))
							}
						/>
					))}
					<div className="flex gap-3">
						{offset > 0 && (
							<button
								type="button"
								className={styles.link}
								onClick={() => setOffset(Math.max(0, offset - 20))}
							>
								Newer snapshots
							</button>
						)}
						{request.data.next_offset !== null && (
							<button
								type="button"
								className={styles.link}
								onClick={() => setOffset(request.data.next_offset ?? offset)}
							>
								Older snapshots
							</button>
						)}
					</div>
				</>
			)}
		</div>
	);
}

export function BaselineTracking({
	results,
}: {
	results: PerformanceResult[];
}) {
	const [open, setOpen] = useState(false);
	return (
		<details
			className={`${styles.panel} space-y-4`}
			onToggle={(event) => setOpen(event.currentTarget.open)}
		>
			<summary className="font-semibold">Baseline tracking</summary>
			{open && <BaselinePanel results={results} />}
		</details>
	);
}
