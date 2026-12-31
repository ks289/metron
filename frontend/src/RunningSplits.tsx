import { useCallback, useState } from "react";
import { ExplorerError, getRunning, type Recording } from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { distance, duration } from "@/format";
import * as styles from "@/Performance.styles";
import { useRequest } from "@/useRequest";

const pace = (n: number | null) => (n === null ? "—" : `${duration(n)}/km`);
export function RunningSplits({ recording: r }: { recording: Recording }) {
	const [retry, setRetry] = useState(0);
	const request = useRequest(
		useCallback(
			(signal) => {
				void retry;
				return getRunning(r.id, r.selection, signal);
			},
			[r.id, r.selection, retry],
		),
	);
	if (request.phase === "loading")
		return <p role="status">Checking recorded movement…</p>;
	if (
		request.phase === "failed" &&
		request.error instanceof ExplorerError &&
		request.error.status === 404 &&
		request.error.code === "Not Found"
	)
		return (
			<p role="status">
				This server doesn’t support running splits or treadmill pace edits.
				Restart Metron with <code>./start.sh</code>, then reload this page.
			</p>
		);
	if (request.phase === "failed")
		return (
			<p role="status">
				Running splits couldn’t load.{" "}
				<button
					className={styles.link}
					type="button"
					onClick={() => setRetry((v) => v + 1)}
				>
					Retry splits
				</button>
			</p>
		);
	const b = request.data;
	if (b.issue)
		return (
			<p className={styles.secondary}>
				Running splits unavailable. Timer events are missing, incomplete or
				disagree with the recording. Recorded laps remain below.
			</p>
		);
	const timer = r.timer_duration_s;
	const max = Math.max(1, ...b.splits.map((s) => s.pace_s_km));
	return (
		<section className={`${styles.panel} space-y-3`}>
			<h2 className="text-lg font-semibold">
				Running splits{" "}
				<CalculationInfo name="Running splits">
					Inferred from consecutive one-second samples while the timer runs.
					Running requires 150–250 steps/min and 1.8–10 m/s. Walking requires
					movement below 140 steps/min and 2.2 m/s. Standing requires zero
					speed, steps and distance change. Other intervals and gaps are
					uncertain. Pauses are between timer stops and restarts. {b.version}
				</CalculationInfo>
			</h2>
			<p className={styles.secondary}>
				Only likely running counts toward each kilometre, including jogging
				recoveries. Slow running and brisk walking can be misclassified.
				Distances use sample increments and may differ from calibrated mileage.{" "}
				{b.corrected_s > 0
					? `Saved treadmill pace applied to ${duration(b.corrected_s)} of running within verified laps.`
					: "No pace overrides applied."}
			</p>
			<div className="grid gap-3 sm:grid-cols-2">
				<p className={styles.feedback}>
					Recorded · timer
					<strong className="block">
						{duration(timer)} · {distance(r.distance_m)} ·{" "}
						{pace(timer && r.distance_m ? (timer * 1000) / r.distance_m : null)}
					</strong>
				</p>
				<p className={styles.feedback}>
					Running only · inferred
					<strong className="block">
						{duration(b.running_s)} · {distance(b.running_m)} ·{" "}
						{pace(b.pace_s_km)}
					</strong>
				</p>
			</div>
			<dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
				{[
					["Walking", duration(b.walking_s)],
					["Stationary", duration(b.stationary_s)],
					["Timer paused", duration(b.pause_s)],
					["Uncertain", duration(b.uncertain_s)],
				].map(([name, value]) => (
					<div key={name}>
						<dt className="text-muted">{name}</dt>
						<dd className="font-medium tabular-nums">{value}</dd>
					</div>
				))}
			</dl>
			{b.splits.length ? (
				<div className={`${styles.tableFrame} max-h-80`}>
					<table
						aria-label="Running-only kilometre splits"
						className={styles.table}
					>
						<thead className="sticky top-0 z-10 bg-panel">
							<tr>
								<th>Split</th>
								<th>Distance</th>
								<th>Time</th>
								<th>Pace</th>
							</tr>
						</thead>
						<tbody>
							{b.splits.map((s) => (
								<tr key={s.number}>
									<th scope="row">
										{s.number}
										{s.distance_m < 999.999 ? " · partial" : ""}
									</th>
									<td>
										{s.distance_m < 999.999
											? `${+s.distance_m.toFixed(1)} m`
											: "1 km"}
									</td>
									<td>{duration(s.time_s)}</td>
									<td className="sm:w-1/2">
										<div className="flex items-center gap-4">
											<span className="shrink-0 sm:w-20">
												{pace(s.pace_s_km)}
											</span>
											<span
												aria-hidden="true"
												className="hidden h-2 flex-1 sm:block"
											>
												<span
													className="block h-full rounded-full bg-accent/60"
													style={{ width: `${(100 * s.pace_s_km) / max}%` }}
												/>
											</span>
										</div>
									</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			) : (
				<p>
					{b.running_s === null
						? "Insufficient movement evidence."
						: "No confirmed running intervals."}
				</p>
			)}
		</section>
	);
}
