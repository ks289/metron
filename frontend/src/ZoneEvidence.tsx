import { useCallback, useEffect, useRef, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import {
	confirmRaceRecording,
	ExplorerError,
	getZoneEvidence,
	type ZoneEvidence as Report,
} from "@/api/explorer";
import { distance, duration, localDate, measurement } from "@/format";
import * as styles from "@/Intensity.styles";
import { ProvisionalZones } from "@/ProvisionalZones";
import { useRequest } from "@/useRequest";
import { zoneValue } from "@/zoneFormat";

const reasons: Record<string, string> = {
	no_timer_events: "Missing timer events",
	ambiguous_timer_events: "Ambiguous timer events",
	timer_summary_mismatch: "Timer duration mismatch",
	short_or_unknown_timer_summary: "Short or unknown timer duration",
	no_steady_covered_window:
		"No steady 20-minute window with continuous pace coverage",
};

type Race = Report["races"][number];
type Recording = Race["candidates"][number];

const pace = (seconds: number) =>
	`${zoneValue(Math.round(seconds), "pace")} /km`;
const environment = (indoor: boolean | null) =>
	indoor === true
		? "Indoor"
		: indoor === false
			? "Outdoor"
			: "Environment unknown";

function RaceRecording({
	value,
	linked,
}: {
	value: Recording;
	linked: boolean;
}) {
	return (
		<div>
			<a
				className="font-medium text-accent hover:underline"
				href={`/activities/${value.id}`}
			>
				{value.title}
			</a>
			<p className={styles.small}>
				{value.day ?? "Local date unknown"} · {distance(value.distance_m)}{" "}
				recorded · {duration(value.elapsed_s)} elapsed ·{" "}
				{duration(value.timer_s)} timer
			</p>
			<p className={styles.small}>
				{linked ? "Linked Garmin recording" : "Unconfirmed Garmin candidate"} ·
				Average HR {measurement(value.avg_hr_bpm, "bpm")}
			</p>
		</div>
	);
}

function RaceEvidence({
	report,
	onLinked,
}: {
	report: Report;
	onLinked: () => void;
}) {
	const [working, setWorking] = useState(false);
	const [error, setError] = useState("");
	const pending = useRef<AbortController | null>(null);
	useEffect(() => () => pending.current?.abort(), []);

	async function confirm(race: Race, candidate: Recording) {
		if (pending.current) return;
		const controller = new AbortController();
		pending.current = controller;
		setError("");
		setWorking(true);
		try {
			await confirmRaceRecording(race, candidate, controller.signal);
			if (!controller.signal.aborted) onLinked();
		} catch (error) {
			if (!controller.signal.aborted)
				setError(
					error instanceof ExplorerError && error.status === 409
						? "This result or recording changed. Refresh the evidence and review the link again."
						: "Couldn’t confirm the recording link. Try again.",
				);
		} finally {
			pending.current = null;
			if (!controller.signal.aborted) setWorking(false);
		}
	}

	return (
		<section className={styles.panel} aria-labelledby="race-evidence-heading">
			<h2 className="text-lg font-semibold" id="race-evidence-heading">
				Race evidence
			</h2>
			{report.races.length === 0 && (
				<p className={styles.small}>No saved race results in this view.</p>
			)}
			{error && (
				<p role="alert" className="my-2 text-sm">
					{error}
				</p>
			)}
			<ul className="divide-y divide-line">
				{report.races.map((race) => (
					<li key={race.id} className="space-y-2 py-3">
						<p className="font-semibold">
							{race.name} · {race.day}
						</p>
						<p className={styles.small}>
							{distance(race.distance_m)} declared · {duration(race.finish_s)}{" "}
							finish · {pace(race.pace_s_km)} ·{" "}
							{race.timing === "unknown"
								? "Unknown timing basis"
								: "Athlete-entered race result"}
						</p>
						{race.linked ? (
							<RaceRecording value={race.linked} linked />
						) : race.candidates.length ? (
							race.candidates.map((candidate) => (
								<div
									className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3"
									key={candidate.id}
								>
									<RaceRecording value={candidate} linked={false} />
									<button
										type="button"
										className={action}
										disabled={working}
										onClick={() => void confirm(race, candidate)}
									>
										Confirm recording link
									</button>
								</div>
							))
						) : (
							<p className={styles.small}>No matching recording found.</p>
						)}
					</li>
				))}
			</ul>
		</section>
	);
}

export function ZoneEvidencePage() {
	const [today] = useState(() => localDate(new Date()));
	const [asOf, setAsOf] = useState(() => {
		const day = new URLSearchParams(window.location.search).get("as_of");
		return day && /^\d{4}-\d{2}-\d{2}$/.test(day) && day <= today ? day : today;
	});
	const [previewRevision, setPreviewRevision] = useState(0);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const [load, setLoad] = useState(() => getZoneEvidence);
	const report = useRequest(
		useCallback(
			(signal) => load(asOf, timezone, signal),
			[load, asOf, timezone],
		),
	);
	const refresh = () => {
		setLoad(
			() =>
				(...args: Parameters<typeof getZoneEvidence>) =>
					getZoneEvidence(...args),
		);
		setPreviewRevision((value) => value + 1);
	};
	return (
		<div className="space-y-5">
			<header>
				<a
					className="text-sm text-accent hover:underline"
					href="/training/zones"
				>
					Back to Zone settings
				</a>
				<h1 className="mt-3 text-3xl font-semibold tracking-tight">
					Starting-zone evidence
				</h1>
				<p className={`mt-2 ${styles.small}`}>
					Review recent running observations and race recordings before adopting
					any zones.
				</p>
			</header>
			<label className={`max-w-56 ${styles.input}`}>
				Evidence through
				<input
					className={field}
					type="date"
					max={today}
					value={asOf}
					onChange={(e) => {
						if (e.target.value && e.target.value <= today)
							setAsOf(e.target.value);
					}}
				/>
			</label>
			<ProvisionalZones
				key={previewRevision}
				method="week"
				asOf={asOf}
				timezone={timezone}
				evidencePage
			/>

			{report.phase === "loading" && (
				<p role="status">Reviewing recent recordings…</p>
			)}
			{report.phase === "failed" && (
				<div role="alert" className={styles.panel}>
					<p>Starting-zone evidence unavailable.</p>
					<button className={`mt-3 ${action}`} type="button" onClick={refresh}>
						Retry
					</button>
				</div>
			)}
			{report.phase === "ready" && (
				<>
					<button className={action} type="button" onClick={refresh}>
						Refresh evidence
					</button>
					<RaceEvidence report={report.data} onLinked={refresh} />
					<section className={styles.panel} aria-labelledby="steady-evidence">
						<h2 className="text-lg font-semibold" id="steady-evidence">
							Sustained running observations
						</h2>
						<p className={`mt-1 ${styles.small}`}>
							{report.data.qualifying} of {report.data.examined} recordings had
							a qualifying pace window · {report.data.first} through{" "}
							{report.data.as_of}
						</p>
						{report.data.observations.length > 0 && (
							<div className="mt-3 overflow-auto">
								<table
									className={table}
									aria-label="Observed sustained running"
								>
									<thead>
										<tr>
											{[
												"Recording",
												"Context",
												"Pace",
												"Mean HR",
												"HR coverage",
												"Altitude span",
											].map((name) => (
												<th scope="col" className={cell} key={name}>
													{name}
												</th>
											))}
										</tr>
									</thead>
									<tbody>
										{report.data.observations.map(
											({ recording, purpose, window }) => (
												<tr key={recording.id}>
													<th scope="row" className={cell}>
														<a
															className="text-accent hover:underline"
															href={`/activities/${recording.id}`}
														>
															{recording.title}
														</a>
													</th>
													<td className={cell}>
														{environment(recording.indoor)}
														{purpose && ` · ${purpose}`}
													</td>
													<td className={cell}>{pace(window.pace_s_km)}</td>
													<td className={cell}>
														{measurement(window.hr_bpm, "bpm")}
													</td>
													<td className={cell}>
														{duration(window.hr_covered_s)} of{" "}
														{duration(window.seconds)}
													</td>
													<td className={cell}>
														{measurement(window.altitude_span_m, "m")}
													</td>
												</tr>
											),
										)}
									</tbody>
								</table>
							</div>
						)}
						<details className="mt-4 text-sm">
							<summary className="cursor-pointer font-medium">
								Screening method and excluded recordings
							</summary>
							<p className={`mt-2 ${styles.small}`}>
								{report.data.method} · Recent examples by environment. Each
								shows the fastest qualifying 20-minute window in that run.
								Continuous pace coverage and similar speeds across the two
								halves qualify a window for review.
							</p>
							<ul className={`mt-2 ${styles.small}`}>
								{Object.entries(report.data.excluded).map(([reason, count]) => (
									<li key={reason}>
										{reasons[reason] ?? reason} · {count}
									</li>
								))}
							</ul>
						</details>
					</section>
				</>
			)}
		</div>
	);
}
