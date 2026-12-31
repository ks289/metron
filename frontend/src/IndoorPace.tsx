import { useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import {
	ExplorerError,
	type IndoorView,
	indoorPace,
	savePace,
} from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { distance, duration } from "@/format";
import * as styles from "@/Performance.styles";
import { useRequest } from "@/useRequest";

export function parsePace(raw: string) {
	const input = raw.trim();
	const parts = /^(\d{1,2}):([0-5]\d)$/.exec(input);
	const seconds = parts
		? Number(parts[1]) * 60 + Number(parts[2])
		: /^\d+(\.\d+)?$/.test(input)
			? 3600 / Number(input)
			: NaN;
	return seconds >= 60 && seconds <= 3600 ? seconds : null;
}

function Editor({
	id,
	initial,
	onChange,
}: {
	id: string;
	initial: IndoorView;
	onChange: () => void;
}) {
	const [view, setView] = useState(initial);
	const [all, setAll] = useState("");
	const [draft, setDraft] = useState<Record<string, string>>({});
	const [busy, setBusy] = useState(false);
	const [message, setMessage] = useState("");
	const paces = { ...view.paces };
	let valid = true;
	for (const [seq, input] of Object.entries(draft)) {
		if (!input.trim()) delete paces[seq];
		else {
			const value = parsePace(input);
			if (value === null) valid = false;
			else paces[seq] = value;
		}
	}
	const residual =
		view.calibrated_m === null || view.lap_total_m === null
			? null
			: view.reps.reduce(
					(sum, r) =>
						sum +
						(paces[r.seq] ? (1000 * r.seconds) / paces[r.seq] - r.metres : 0),
					view.lap_total_m - view.calibrated_m,
				);
	function apply(text: string) {
		setDraft(Object.fromEntries(view.reps.map((r) => [r.seq, text])));
		setMessage("");
		setAll("");
	}
	async function save() {
		setBusy(true);
		try {
			const next = await savePace(id, view, paces);
			setView(next);
			setDraft({});
			setMessage(
				Object.keys(next.paces).length
					? "Actual paces saved."
					: "Garmin paces restored.",
			);
			onChange();
		} catch (e) {
			setMessage(
				e instanceof ExplorerError && e.status === 409
					? "Recording or paces changed. Reload before editing."
					: "Couldn’t save paces. Try again.",
			);
		} finally {
			setBusy(false);
		}
	}
	return (
		<section className={styles.panel}>
			<h2 className="text-lg font-semibold">
				Treadmill pace{" "}
				<CalculationInfo name="Treadmill pace">
					Garmin pace divides lap timer by lap distance. Actual pace replaces
					distance for work comparisons only. The difference below subtracts
					calibrated distance from the revised lap sum. Missing lap distances
					prevent reconciliation.
				</CalculationInfo>
			</h2>
			<p className={styles.secondary}>
				Enter an actual pace (3:50) or speed (15.6 km/h, enter 15.6). Blank uses
				Garmin. Targets, recorded splits and total mileage stay unchanged.
			</p>
			{view.stale && (
				<p role="alert">
					Recording changed. Earlier overrides are inactive. Review these laps
					before saving again.
				</p>
			)}
			{!view.reps.length ? (
				<p>No timed work laps with distance available.</p>
			) : (
				<fieldset className="mt-4 space-y-3" disabled={busy}>
					{view.marked ? (
						<div className="flex flex-wrap items-center gap-2">
							<input
								className={field}
								aria-label="Set pace"
								placeholder="3:50 or 15.6"
								value={all}
								onChange={(e) => setAll(e.target.value)}
							/>
							<button
								type="button"
								className={action}
								disabled={!parsePace(all)}
								onClick={() => apply(all)}
							>
								Apply to all work reps
							</button>
						</div>
					) : (
						<p>
							Garmin didn’t distinguish work from recovery. Edit work laps
							individually.
						</p>
					)}
					<div className={styles.tableFrame}>
						<table className={styles.table}>
							<thead>
								<tr>
									<th>Lap</th>
									<th>Time</th>
									<th>Garmin</th>
									<th>Actual pace or speed</th>
									<th>Effective</th>
								</tr>
							</thead>
							<tbody>
								{view.reps.map((r) => {
									const original = (r.seconds * 1000) / r.metres;
									const raw =
										draft[r.seq] ??
										(view.paces[r.seq]
											? view.paces[r.seq] === 3600
												? "60:00"
												: duration(view.paces[r.seq])
											: "");
									const invalid = !!raw.trim() && !parsePace(raw);
									return (
										<tr key={r.seq}>
											<td>{r.seq + 1}</td>
											<td>{duration(r.seconds)}</td>
											<td>{duration(original)}/km</td>
											<td>
												<input
													aria-label={`Lap ${r.seq + 1} pace`}
													aria-invalid={invalid}
													className={`${field} w-28`}
													value={raw}
													placeholder="Garmin"
													onChange={(e) => {
														setMessage("");
														setDraft({ ...draft, [r.seq]: e.target.value });
													}}
												/>
											</td>
											<td
												className={
													paces[r.seq] ? "font-semibold text-accent" : ""
												}
											>
												{invalid
													? "Check pace"
													: `${duration(paces[r.seq] ?? original)}/km`}
												{paces[r.seq] && !invalid ? " · Local" : ""}
											</td>
										</tr>
									);
								})}
							</tbody>
						</table>
					</div>
					<p className={styles.secondary}>
						Calibrated total · {distance(view.calibrated_m)}{" "}
						{valid &&
							residual !== null &&
							(Math.round(residual) === 0
								? " · Lap sum matches total"
								: ` · Revised lap sum is ${Math.abs(Math.round(residual))} m ${residual < 0 ? "below" : "above"} total`)}
					</p>
					{!valid && (
						<p role="alert">
							Use m:ss per km or a speed between 1 and 60 km/h.
						</p>
					)}
					<div className="flex flex-wrap gap-3">
						<button
							type="button"
							className={action}
							disabled={
								!valid || !!all || (!Object.keys(draft).length && !view.stale)
							}
							onClick={save}
						>
							Save actual paces
						</button>
						<button
							type="button"
							className={styles.link}
							onClick={() => apply("")}
						>
							Clear all overrides
						</button>
					</div>
				</fieldset>
			)}
			{message && <p role="status">{message}</p>}
		</section>
	);
}
export function IndoorPace({
	id,
	selection,
	onChange,
}: {
	id: string;
	selection: number;
	onChange: () => void;
}) {
	const request = useRequest(
		useCallback((signal) => indoorPace(id, signal), [id]),
	);
	if (request.phase === "loading") return <p>Loading treadmill laps…</p>;
	if (request.phase === "failed")
		return request.error instanceof ExplorerError &&
			request.error.status === 404 ? null : (
			<p role="alert">Couldn’t load treadmill laps. Reload to retry.</p>
		);
	if (request.data.selection !== selection)
		return <p role="alert">Reload to review updated laps.</p>;
	return <Editor id={id} initial={request.data} onChange={onChange} />;
}
