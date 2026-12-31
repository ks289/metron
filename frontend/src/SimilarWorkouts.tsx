import { useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import {
	type ComparedWorkout,
	getSimilarWorkouts,
	saveInsightReview,
	type WorkoutMatch,
} from "@/api/explorer";
import { distance, duration, measurement } from "@/format";
import * as styles from "@/TrainingInsights.styles";
import { useRequest } from "@/useRequest";

const reasons: Record<string, string> = {
	environment_unknown: "Environment is unknown",
	different_environment: "Different environments",
	different_intended_purpose: "Different intended purposes",
	pace_source_unknown: "Pace source needs review",
	different_pace_source: "Different pace measurement sources",
	different_repeat_basis: "Work set by different units",
	different_work_length: "Different work length",
	different_total_work: "Different total work",
	different_repeat_count: "Different number of repetitions",
	recovery_unknown: "Recovery evidence is incomplete",
	different_recovery_duration: "Different recovery duration",
	different_recovery_type: "Different recovery type",
};
const pace = (value: number | null) =>
	value === null ? "Pace unavailable" : `${duration(value)}/km`;

function Evidence({ workout }: { workout: ComparedWorkout }) {
	const { prescription: p, execution: e } = workout;
	const describe = p.work_unit === "metres" ? distance : duration;
	return (
		<>
			<p className={styles.muted}>
				{p.environment} · {p.pace_basis.replaceAll("_", " ")}
				{e.corrected && " · Athlete-corrected pace"}
			</p>
			<p className={styles.muted}>
				Work · {p.work.map(describe).join(" / ")}
				{p.recovery.length > 0 &&
					` · Recovery ${p.recovery.map(duration).join(" / ")}`}
			</p>
			<p className={styles.muted}>
				{distance(e.work_m)} · {duration(e.work_s)} · {pace(e.pace_s_km)}
				{e.rep_spread_s_km !== null &&
					` · Rep spread ${Math.round(e.rep_spread_s_km)} s/km`}
			</p>
			<p className={styles.muted}>
				{e.hr === null
					? "Work HR unavailable"
					: `${measurement(e.hr, "bpm")} across ${duration(e.hr_s)}`}
				{e.rpe !== null && ` · Workout RPE ${e.rpe}/10`}
			</p>
		</>
	);
}

function MatchCard({
	match,
	reload,
}: {
	match: WorkoutMatch;
	reload: () => void;
}) {
	const [status, setStatus] = useState<"idle" | "saving" | "failed">("idle");
	const excluded = match.review?.choice === "excluded";
	async function toggle() {
		setStatus("saving");
		try {
			await saveInsightReview(
				match.review_key,
				excluded ? "included" : "excluded",
				null,
			);
			reload();
		} catch {
			setStatus("failed");
		}
	}
	return (
		<li className={styles.item}>
			<a className={styles.link} href={`/activities/${match.workout.id}`}>
				{match.workout.title}
			</a>
			{match.differences.length > 0 && (
				<p className="text-sm">
					{match.differences.map((r) => reasons[r] ?? r).join(" · ")}
				</p>
			)}
			<Evidence workout={match.workout} />
			{match.pace_delta !== null && (
				<p className="text-sm">
					Selected workout ·{" "}
					{Math.abs(match.pace_delta) < 0.5
						? "under 1 s/km difference"
						: `${Math.round(Math.abs(match.pace_delta))} s/km ${match.pace_delta < 0 ? "faster" : "slower"}`}
				</p>
			)}
			<button
				className={action}
				type="button"
				onClick={toggle}
				disabled={status === "saving"}
			>
				{excluded ? "Restore comparison" : "Exclude this match"}
			</button>
			{status === "failed" && (
				<p role="alert">Couldn’t save the comparison choice. Try again.</p>
			)}
		</li>
	);
}

function Results({ id }: { id: string }) {
	const [weeks, setWeeks] = useState("12");
	const [revision, setRevision] = useState(0);
	const load = useCallback(
		(signal: AbortSignal) => {
			void revision;
			return getSimilarWorkouts(id, weeks, signal);
		},
		[id, weeks, revision],
	);
	const result = useRequest(load);
	const redraw = () => setRevision((n) => n + 1);
	const ready = result.phase === "ready" ? result.data : null;
	return (
		<div className="space-y-4 pt-3">
			<label className="flex items-center gap-2 text-sm">
				Look back
				<select
					className={field}
					value={weeks}
					onChange={(event) => setWeeks(event.target.value)}
				>
					<option value="12">12 weeks</option>
					<option value="26">26 weeks</option>
					<option value="52">52 weeks</option>
				</select>
			</label>
			{result.phase === "loading" && (
				<p role="status">Finding comparable workouts…</p>
			)}
			{result.phase === "failed" && (
				<button className={action} type="button" onClick={redraw}>
					Workout comparisons unavailable. Retry
				</button>
			)}
			{ready && !ready.anchor && (
				<p className={styles.muted}>
					This recording has no supported main-work structure for a comparison.
				</p>
			)}
			{ready?.anchor && (
				<>
					<div className={styles.item}>
						<h3 className="font-semibold">Selected workout</h3>
						<Evidence workout={ready.anchor} />
					</div>
					{[
						["Work pace", ready.pace_trend, pace],
						["Work time", ready.work_trend, duration],
						["Workout RPE", ready.rpe_trend, (v: number) => v.toFixed(1)],
					].map(([label, trend, format]) => {
						if (
							typeof label !== "string" ||
							!trend ||
							typeof trend !== "object" ||
							typeof format !== "function"
						)
							return null;
						return (
							<p key={label} className={styles.muted}>
								{label} median · {format(trend.earlier)} → {format(trend.later)}{" "}
								across {trend.count} comparable workouts. Range{" "}
								{format(trend.minimum)}–{format(trend.maximum)}.
							</p>
						);
					})}
					<h3 className="font-semibold">Close matches</h3>
					{ready.close.length ? (
						<ul className={styles.list}>
							{ready.close.map((m) => (
								<MatchCard key={m.review_key} match={m} reload={redraw} />
							))}
						</ul>
					) : (
						<p className={styles.muted}>No close matches in this window.</p>
					)}
					{[
						["Other comparisons", ready.qualified],
						["Excluded comparisons", ready.excluded],
					].map(
						([label, items]) =>
							typeof label === "string" &&
							Array.isArray(items) &&
							items.length > 0 && (
								<details key={label}>
									<summary className={styles.details}>
										{label} ({items.length})
									</summary>
									<ul className={`mt-3 ${styles.list}`}>
										{items.map((m) => (
											<MatchCard key={m.review_key} match={m} reload={redraw} />
										))}
									</ul>
								</details>
							),
					)}
				</>
			)}
		</div>
	);
}

export function SimilarWorkouts({ id }: { id: string }) {
	const [open, setOpen] = useState(false);
	return (
		<details
			className={styles.panel}
			onToggle={(event) => setOpen(event.currentTarget.open)}
		>
			<summary className={styles.details}>Compare similar workouts</summary>
			{open && <Results id={id} />}
		</details>
	);
}
