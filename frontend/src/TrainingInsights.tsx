import { useCallback, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import {
	getTrainingConsistency,
	saveInsightReview,
	type TrainingFlag,
} from "@/api/explorer";
import { distance, duration } from "@/format";
import * as styles from "@/TrainingInsights.styles";
import { useRequest } from "@/useRequest";

const activities = (first: string, last: string) =>
	`/?${new URLSearchParams({ first, last })}`;
const labels: Record<string, string> = {
	race_or_test: "Race or time trial",
	work_and_effort: "Work structure and RPE",
	reported_effort: "RPE evidence",
	work_structure: "Work structure evidence",
};

function FlagReview({
	flag,
	reload,
}: {
	flag: TrainingFlag;
	reload: () => void;
}) {
	const [choice, setChoice] = useState(flag.review?.choice ?? "context");
	const [note, setNote] = useState(flag.review?.note ?? "");
	const [status, setStatus] = useState("idle");
	return (
		<li className={styles.item}>
			<a className={styles.link} href={activities(flag.first, flag.last)}>
				{flag.kind === "lower_volume"
					? "Lower-volume week"
					: "Confirmed break in running"}{" "}
				· {flag.first} to {flag.last}
			</a>
			{flag.typical_m !== null && (
				<p className={styles.muted}>
					{distance(flag.distance_m)} compared with recent weekly median{" "}
					{distance(flag.typical_m)}.
				</p>
			)}
			{flag.review && (
				<p className={styles.muted}>
					Reviewed · {flag.review.choice}
					{flag.review.note ? ` · ${flag.review.note}` : ""}
				</p>
			)}
			<details>
				<summary className={styles.details}>Add context or correct</summary>
				<form
					className="mt-2 flex flex-wrap items-end gap-2"
					onSubmit={async (event) => {
						event.preventDefault();
						setStatus("saving");
						try {
							await saveInsightReview(flag.review_key, choice, note || null);
							reload();
						} catch {
							setStatus("failed");
						}
					}}
				>
					<label className="grid gap-1 text-sm">
						Interpretation
						<select
							className={field}
							value={choice}
							onChange={(event) => setChoice(event.target.value)}
						>
							<option value="context">Add context</option>
							<option value="cutback">Planned cutback</option>
							<option value="interruption">Interruption</option>
							<option value="dismissed">Dismiss interpretation</option>
						</select>
					</label>
					<label className="grid gap-1 text-sm">
						Note
						<input
							className={field}
							maxLength={500}
							value={note}
							onChange={(event) => setNote(event.target.value)}
						/>
					</label>
					<button
						className={action}
						type="submit"
						disabled={status === "saving"}
					>
						Save review
					</button>
					{status === "failed" && <p role="alert">Couldn’t save the review.</p>}
				</form>
			</details>
		</li>
	);
}

export function TrainingInsights({
	asOf,
	timezone,
}: {
	asOf: string;
	timezone: string;
}) {
	const [revision, setRevision] = useState(0);
	const load = useCallback(
		(signal: AbortSignal) => {
			void revision;
			return getTrainingConsistency(asOf, timezone, signal);
		},
		[asOf, timezone, revision],
	);
	const result = useRequest(load);
	const redraw = () => setRevision((n) => n + 1);
	return (
		<section className={styles.panel} aria-labelledby="training-insights">
			<h2 id="training-insights" className="text-xl font-semibold">
				Progression and consistency
			</h2>
			{result.phase === "loading" && (
				<p role="status">Checking training history…</p>
			)}
			{result.phase === "failed" && (
				<button className={action} type="button" onClick={redraw}>
					Training insights unavailable. Retry
				</button>
			)}
			{result.phase === "ready" &&
				(() => {
					const data = result.data;
					const compare = data.comparison;
					return (
						<>
							<h3 className="font-semibold">
								Last four closed weeks versus the previous four
							</h3>
							{compare ? (
								<dl className={styles.list}>
									{[
										["Previous", compare.baseline],
										["Recent", compare.recent],
									].map(
										([name, summary]) =>
											typeof name === "string" &&
											typeof summary === "object" && (
												<div className={styles.item} key={name}>
													<dt>
														<a
															className={styles.link}
															href={activities(summary.first, summary.last)}
														>
															{name} · {summary.first} to {summary.last}
														</a>
													</dt>
													<dd>
														{distance(summary.distance_m)} ·{" "}
														{duration(summary.timer_s)} · {summary.running_days}{" "}
														running days
													</dd>
													<dd className={styles.muted}>
														{summary.hard_sessions} hard sessions with
														supporting evidence
													</dd>
													{(["pace", "hr"] as const).map((track) => {
														const e = summary[track];
														return (
															<dd key={track} className={styles.muted}>
																{track === "hr" ? "HR" : "Pace"} above LT2 ·{" "}
																{e
																	? `${duration(e.above_lt2_s)} · ${duration(e.covered_s)} of ${duration(e.active_s)} active time classified · zone v${e.revision}`
																	: "Unavailable without an approved zone reference"}
															</dd>
														);
													})}
												</div>
											),
									)}
								</dl>
							) : (
								<p className={styles.muted}>
									A four-week comparison needs eight comparable closed weeks
									with verified coverage. Known totals are shown below.
								</p>
							)}
							<details>
								<summary className={styles.details}>
									Weekly coverage and volume
								</summary>
								<div className="overflow-x-auto">
									<table className={table}>
										<thead>
											<tr>
												{[
													"Week of",
													"Distance",
													"Timer",
													"Running days",
													"Rest days",
													"Unknown days",
													"Checked",
												].map((h) => (
													<th scope="col" className={cell} key={h}>
														{h}
													</th>
												))}
											</tr>
										</thead>
										<tbody>
											{data.weeks.map((w) => (
												<tr key={w.first}>
													<th scope="row" className={cell}>
														<a
															className={styles.link}
															href={activities(w.first, w.through)}
														>
															{w.first}
														</a>
													</th>
													{[
														["distance", distance(w.distance_m)],
														["timer", duration(w.timer_s)],
														["running", w.running_days],
														["rest", w.rest_days],
														["unknown", w.unknown_days],
														[
															"checked",
															`${w.checked_days}/${w.days}${w.complete ? "" : " · partial"}`,
														],
													].map(([key, value]) => (
														<td className={cell} key={key}>
															{value}
														</td>
													))}
												</tr>
											))}
										</tbody>
									</table>
								</div>
							</details>
							<h3 className="font-semibold">Comparable workout execution</h3>
							{data.workout ? (
								<div className={styles.item}>
									<p>
										<a
											className={styles.link}
											href={`/activities/${data.workout.anchor.id}`}
										>
											{data.workout.anchor.title}
										</a>{" "}
										compared with{" "}
										<a
											className={styles.link}
											href={`/activities/${data.workout.prior.workout.id}`}
										>
											{data.workout.prior.workout.title}
										</a>
									</p>
									<p className={styles.muted}>
										Main-work pace ·{" "}
										{duration(data.workout.anchor.execution.pace_s_km)}/km
										versus{" "}
										{duration(data.workout.prior.workout.execution.pace_s_km)}
										/km.
									</p>
									{data.workout.pace_trend && (
										<p className={styles.muted}>
											Median work pace ·{" "}
											{duration(data.workout.pace_trend.earlier)}/km →{" "}
											{duration(data.workout.pace_trend.later)}/km across{" "}
											{data.workout.pace_trend.count} close matches including
											the selected workout.
										</p>
									)}
								</div>
							) : (
								<p className={styles.muted}>
									No recent close workout match with comparable work pace in
									this period.
								</p>
							)}
							<h3 className="font-semibold">Consistency observations</h3>
							{data.flags.length ? (
								<ul className={styles.list}>
									{data.flags.map((flag) => (
										<FlagReview
											key={flag.review_key}
											flag={flag}
											reload={redraw}
										/>
									))}
								</ul>
							) : (
								<p className={styles.muted}>
									No lower-volume weeks or confirmed breaks met the current
									criteria.
								</p>
							)}
							<details>
								<summary className={styles.details}>
									Hard-session spacing (
									{data.hard_sessions.filter((s) => !s.candidate).length} with
									supporting evidence)
								</summary>
								<p className={styles.muted}>
									Gaps under 48 hours are highlighted. Timing is measured from
									the prior verified session’s end.
								</p>
								<ul className="mt-2 space-y-2">
									{data.hard_sessions.map((s) => (
										<li key={s.id} className={styles.muted}>
											<a className={styles.link} href={`/activities/${s.id}`}>
												{s.title}
											</a>{" "}
											· {labels[s.evidence] ?? s.evidence}
											{s.candidate && " · Candidate"}
											{s.gap_hours !== null && s.previous && (
												<>
													{" "}
													·{" "}
													<a
														className={styles.link}
														href={`/activities/${s.previous}`}
													>
														{s.gap_hours.toFixed(1)} h since prior workout
													</a>
													{!s.candidate &&
														s.gap_hours < 48 &&
														" · Close spacing"}
												</>
											)}
										</li>
									))}
								</ul>
							</details>
						</>
					);
				})()}
		</section>
	);
}
