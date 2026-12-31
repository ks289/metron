import type { PerformanceResult, RaceRung } from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import * as styles from "@/Performance.styles";
import { clockDuration, distanceName, resultTime } from "@/performanceFormat";

function label(distance: number) {
	return distance === 21097.5
		? "HM"
		: distance === 42195
			? "Marathon"
			: distanceName(distance);
}

function percentage(value: number) {
	if (value === 0) return "0%";
	if (Math.abs(value) < 0.005)
		return value < 0 ? "<0.01% faster" : "<0.01% slower";
	return `${value > 0 ? "+" : ""}${value.toFixed(Math.abs(value) < 0.1 ? 2 : 1)}%`;
}

function Equivalent({ target, index }: { target: RaceRung; index: number }) {
	const seconds = target.equivalents[index];
	if (seconds === undefined) return <td className="text-muted">—</td>;
	const difference = target.difference_pct[index];
	const color =
		difference !== null && difference < 0
			? "var(--color-teal-600)"
			: "var(--color-amber-500)";
	const intensity =
		difference === null ? 0 : Math.min(Math.abs(difference), 5) * 6;
	return (
		<td
			style={{
				backgroundColor: `color-mix(in oklab, ${color} ${intensity}%, white)`,
			}}
		>
			{clockDuration(seconds)}
			{difference !== null && (
				<span className="block text-xs">{percentage(difference)}</span>
			)}
		</td>
	);
}

export function RaceMatrix({
	rows,
	anchors,
	exponent,
}: {
	rows: RaceRung[];
	anchors: PerformanceResult[];
	exponent: number;
}) {
	return (
		<div className="space-y-2">
			<h3 className="font-semibold">
				Equivalent performances{" "}
				<CalculationInfo name="Equivalent performances">
					Read across from the achieved distance. Each equivalent uses the row’s
					finish time × (column distance ÷ row distance) raised to {exponent}.
					The percentage is 100 × (equivalent time ÷ column PB − 1). Colour
					deepens up to 5% either way. Without a column PB there is no
					percentage. Longer extrapolations are less certain.
				</CalculationInfo>
			</h3>
			<p className={styles.secondary}>
				Rows start from achieved PBs. Columns show equivalent times, not current
				fitness predictions.
			</p>
			<div className={styles.tableFrame}>
				<table aria-label="Equivalent performances" className={styles.matrix}>
					<thead className="bg-panel">
						<tr>
							<th scope="col" rowSpan={2} className={styles.matrixLabel}>
								Achieved ↓
							</th>
							<th scope="colgroup" colSpan={rows.length}>
								Equivalent distance →
							</th>
						</tr>
						<tr>
							{rows.map((t) => (
								<th key={t.distance_m} scope="col">
									{label(t.distance_m)}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{rows.map((source) => {
							const index = anchors.findIndex(
								(a) => a.result_id === source.best?.result_id,
							);
							return (
								<tr key={source.distance_m}>
									<th scope="row" className={styles.matrixLabel}>
										{label(source.distance_m)}
										{source.best && (
											<span className="block text-xs text-muted">
												{source.best.event_day}
											</span>
										)}
									</th>
									{rows.map((target) =>
										source.distance_m === target.distance_m ? (
											<td
												key={target.distance_m}
												className={
													source.best ? styles.diagonal : "bg-panel text-muted"
												}
											>
												{source.best ? (
													<>
														{resultTime(source.best.finish_ms)}
														<span className="block text-xs">Actual</span>
													</>
												) : (
													"—"
												)}
											</td>
										) : (
											<Equivalent
												key={target.distance_m}
												target={target}
												index={index}
											/>
										),
									)}
								</tr>
							);
						})}
					</tbody>
				</table>
			</div>
			<div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted">
				<span>
					<span className="mr-1 inline-block size-2.5 rounded-sm bg-accent" />
					Actual PB
				</span>
				<span>
					<span className="mr-1 inline-block size-2.5 rounded-sm bg-teal-600" />
					− Faster than column PB
				</span>
				<span>
					<span className="mr-1 inline-block size-2.5 rounded-sm bg-amber-500" />
					+ Slower than column PB
				</span>
				<span>— No source PB</span>
			</div>
		</div>
	);
}
