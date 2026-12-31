import { cell, table } from "@/App.styles";
import type { Detail } from "@/api/explorer";
import { TimeAxis } from "@/ChartAxes";
import { duration, measurement } from "@/format";
import * as styles from "@/WorkoutStructure.styles";

const shapes: Record<string, string> = {
	steady: "Steady main effort",
	progression: "Progressive main effort",
	repeats: "Work and recovery repetitions",
	strides: "Strides",
	unknown: "No clear structure detected",
};

const reasons: Record<string, string> = {
	fit_work_and_recovery: "Recorded FIT work and recovery steps",
	rpe_recovery: "Recorded RPE of 1–2",
	rpe_easy: "Recorded RPE in your easy range",
	rpe_steady: "Recorded RPE and your steady-effort rule",
	rpe_easy_long_run: "Recorded RPE of 4–5 and more than 20 km",
	linked_result: "Linked race or time-trial result",
	session_member_role: "Role in the grouped workout",
	repeated_work_and_recovery: "Repeated efforts separated by moving recoveries",
	sustained_pace_progression: "Pace increased across sustained blocks",
	sustained_race_relative_effort:
		"Sustained pace near a race reference with effort corroboration",
	duration_and_distance_vs_history:
		"Both duration and distance were high relative to recent runs",
	steady_with_easy_effort: "Steady running and easy effort",
	easy_effort_without_reference:
		"Easy effort with limited pace or heart-rate reference",
	steady_without_effort_confirmation:
		"Easy-looking pace with limited effort evidence",
	garmin_title: "Garmin activity title",
	title_repeat_notation: "Repetitions described in the Garmin activity title",
	insufficient_or_conflicting_evidence:
		"Evidence is insufficient or conflicting",
};

const sources: Record<string, string> = {
	athlete: "Saved segment edits",
	fit: "Recorded FIT workout steps",
	samples: "Recorded movement samples",
};

const roles: Record<string, string> = {
	warmup: "Warm-up",
	cooldown: "Cool-down",
	main: "Main",
	work: "Work",
	recovery: "Recovery",
	other: "Other",
};

export function WorkoutStructure({
	analysis,
	pending,
}: {
	analysis: Detail["workout_analysis"];
	pending: Detail["classification_pending"];
}) {
	if (!analysis && !pending) return null;
	const blocks = analysis?.structure.blocks ?? [];
	const last = Math.max(1, ...blocks.map((block) => block.end_s));
	return (
		<section aria-labelledby="workout-structure" className={styles.panel}>
			<h2 className="text-lg font-semibold" id="workout-structure">
				Workout structure
			</h2>
			{analysis ? (
				<>
					<p>{shapes[analysis.structure.shape]}</p>
					<p className="text-sm text-muted">
						{sources[analysis.structure.method] &&
							`${sources[analysis.structure.method]} · `}
						{reasons[analysis.proposal.reason]}
					</p>
					{analysis.proposal.status === "candidate" && (
						<p className="text-sm">
							Possible purpose · {analysis.proposal.purpose}
						</p>
					)}
					{blocks.length > 0 && (
						<>
							<div className={styles.timeline} aria-hidden="true">
								{blocks.map((block) => (
									<span
										key={block.start_s}
										className={`${styles.segment} ${styles.roleColours[block.role] ?? styles.roleColours.other}`}
										style={{
											left: `${(100 * block.start_s) / last}%`,
											width: `${(100 * (block.end_s - block.start_s)) / last}%`,
										}}
									/>
								))}
							</div>
							<TimeAxis end={last} />
							{analysis.structure.main_s > 0 && (
								<p className="text-sm text-muted">
									Main effort · {duration(analysis.structure.main_s)} active
									{analysis.structure.pace_s_km !== null &&
										` · ${duration(analysis.structure.pace_s_km)}/km sample pace`}
									{analysis.structure.main_hr !== null &&
										` · ${measurement(analysis.structure.main_hr, "bpm")}`}
								</p>
							)}
							<details>
								<summary className="cursor-pointer text-sm text-accent">
									Detected segments
								</summary>
								<div className="max-h-64 overflow-auto">
									<table className={table} aria-label="Detected segments">
										<thead>
											<tr>
												{["Role", "Elapsed range", "FIT lap"].map((label) => (
													<th key={label} className={cell} scope="col">
														{label}
													</th>
												))}
											</tr>
										</thead>
										<tbody>
											{analysis.structure.blocks.map((block) => (
												<tr key={`${block.start_s}-${block.end_s}`}>
													<th scope="row" className={cell}>
														{roles[block.role] ?? block.role}
													</th>
													<td className={cell}>
														{duration(block.start_s)}–{duration(block.end_s)}
													</td>
													<td className={cell}>
														{block.lap == null ? (
															"—"
														) : (
															<a
																href="#laps-title"
																className="text-accent underline"
															>
																{block.lap + 1}
															</a>
														)}
													</td>
												</tr>
											))}
										</tbody>
									</table>
								</div>
							</details>
						</>
					)}
				</>
			) : (
				<p role="status" className="text-sm text-muted">
					Workout analysis is pending.
				</p>
			)}
		</section>
	);
}
