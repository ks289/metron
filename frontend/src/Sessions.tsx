import { useCallback, useEffect, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import {
	ExplorerError,
	getSessionContext,
	getSessionHistory,
	type SessionContext,
	type SessionDetail,
	type SessionEffort,
	type SessionMember,
	saveSession,
} from "@/api/explorer";
import { distance, duration, measurement, missing } from "@/format";
import { box, controlRow, heading, hint, link, panel } from "@/Session.styles";
import { roleLabel, SessionMemberEditor } from "@/SessionEditor";
import { ActivityTrainingLoad } from "@/TrainingLoad";
import { useRequest } from "@/useRequest";

function rating(effort: SessionEffort | null) {
	if (effort?.effective == null) return missing;
	return `${effort.effective}/10 · ${effort.source === "local" ? "Local override" : "Garmin FIT"}`;
}

function durationLabel(value: number | null, complete: boolean) {
	return `${duration(value)}${value !== null && !complete ? " · Partial" : ""}`;
}

function Comparison({ value }: { value: SessionDetail }) {
	const columns = [
		{ label: "Whole session", data: value.whole },
		{ label: "Main effort", data: value.main },
		...(value.recovery.pieces
			? [{ label: "Recovery", data: value.recovery }]
			: []),
	];
	const rpeSource = value.sources.find(
		(source) => source.recording.id === value.rpe_activity_id,
	);
	return (
		<>
			{!value.chronological && (
				<p className={hint}>
					Combined totals are unavailable until the recording times can be
					reconciled.
				</p>
			)}
			{value.segments.some((s) => s.stale) && (
				<p className={hint}>
					Some segments were marked on an earlier recording selection. Review
					their boundaries to include them in current totals.
				</p>
			)}
			<div className="overflow-x-auto">
				<table className={table} aria-label="Session comparison">
					<thead>
						<tr>
							<th className={cell} scope="col">
								Metric
							</th>
							{columns.map(({ label }) => (
								<th key={label} className={cell} scope="col">
									{label}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						<tr>
							<th scope="row" className={cell}>
								Timer time
							</th>
							{columns.map(({ label, data }) => (
								<td key={label} className={cell}>
									{durationLabel(data.timer_s, data.timer_complete)}
								</td>
							))}
						</tr>
						<tr>
							<th scope="row" className={cell}>
								Distance
							</th>
							{columns.map(({ label, data }) => (
								<td key={label} className={cell}>
									{distance(data.distance_m)}
									{data.distance_m !== null && !data.distance_complete
										? " · Partial"
										: ""}
								</td>
							))}
						</tr>
						<tr>
							<th scope="row" className={cell}>
								Average pace
							</th>
							{columns.map(({ label, data }) => (
								<td key={label} className={cell}>
									{data.pace_s_km === null
										? missing
										: `${duration(data.pace_s_km)} min/km${data.pace_complete ? "" : ` · ${duration(data.paired_s)} paired`}`}
								</td>
							))}
						</tr>
						<tr>
							<th scope="row" className={cell}>
								Average heart rate
							</th>
							{columns.map(({ label, data }) => (
								<td key={label} className={cell}>
									{measurement(data.hr_bpm, "bpm")}
									{data.hr_bpm !== null && (
										<span className="block text-xs text-muted">
											{duration(data.hr_s)} observed / {duration(data.timer_s)}{" "}
											timer
										</span>
									)}
								</td>
							))}
						</tr>
					</tbody>
				</table>
			</div>
			<p className="text-sm">
				<strong>Session RPE</strong> · {rating(value.rpe)}
				{rpeSource && (
					<>
						{" "}
						·{" "}
						<a className={link} href={`/activities/${rpeSource.recording.id}`}>
							Whole workout recording
						</a>
					</>
				)}
			</p>
			<ul className="space-y-2">
				{value.members.map((member) => {
					const source = value.sources.find(
						({ recording }) => recording.id === member.activity_id,
					);
					if (!source) return null;
					const effort = source.effort;
					return (
						<li key={member.activity_id} className={box}>
							<p>
								<a className={link} href={`/activities/${member.activity_id}`}>
									{source.recording.title}
								</a>{" "}
								· {roleLabel(member.role)}
							</p>
							<p className={hint}>
								Recording RPE · {rating(effort)}
								{effort?.fit_raw != null && ` · FIT code ${effort.fit_raw}`}
								{effort?.connect_raw != null &&
									` · Connect code ${effort.connect_raw}`}
							</p>
							{member.segments.length > 0 && (
								<ul className={hint}>
									{member.segments.map((part) => (
										<li key={part.start_s}>
											{roleLabel(part.role)} · {duration(part.start_s)}–
											{duration(part.end_s)} · Selection {part.selection}
											{value.segments.some(
												(s) =>
													s.activity_id === member.activity_id &&
													s.segment.start_s === part.start_s &&
													s.stale,
											) && " · Needs review"}
										</li>
									))}
								</ul>
							)}
						</li>
					);
				})}
			</ul>
		</>
	);
}

function History({ id }: { id: string }) {
	const [before, setBefore] = useState<number | null>(null);
	const result = useRequest(
		useCallback(
			(signal) => getSessionHistory(id, before, signal),
			[id, before],
		),
	);
	if (result.phase === "loading")
		return <p className={hint}>Loading history…</p>;
	if (result.phase === "failed")
		return <p className={hint}>History unavailable.</p>;
	return (
		<div className="space-y-2">
			{result.data.items.map((revision) => (
				<div key={revision.revision} className={box}>
					<p className="text-sm font-medium">
						Revision {revision.revision} ·{" "}
						{revision.saved_at && new Date(revision.saved_at).toLocaleString()}
						{revision.members.length === 0 && " · Ungrouped"}
					</p>
					<ul className={hint}>
						{revision.members.map((member, i) => (
							<li key={member.activity_id}>
								<a className={link} href={`/activities/${member.activity_id}`}>
									Recording {i + 1}
								</a>{" "}
								· {roleLabel(member.role)}
								{member.segments.map((part) => (
									<span key={part.start_s} className="block pl-3">
										{roleLabel(part.role)} · {duration(part.start_s)}–
										{duration(part.end_s)} · Selection {part.selection}
									</span>
								))}
							</li>
						))}
					</ul>
				</div>
			))}
			{result.data.next_before !== null && (
				<button
					className={action}
					type="button"
					onClick={() => setBefore(result.data.next_before)}
				>
					Older revisions
				</button>
			)}
			{before !== null && (
				<button
					className={action}
					type="button"
					onClick={() => setBefore(null)}
				>
					Latest revisions
				</button>
			)}
		</div>
	);
}

function SessionView({ initial }: { initial: SessionContext }) {
	const [context, setContext] = useState(initial);
	const [draft, setDraft] = useState<SessionMember[] | null>(null);
	const [addId, setAddId] = useState("");
	const [saving, setSaving] = useState(false);
	const [message, setMessage] = useState("");
	const [history, setHistory] = useState(false);
	const { session, revision, anchor_id: anchor } = context;
	const sources = new Map(
		[...context.nearby, ...(session?.sources ?? [])].map((source) => [
			source.recording.id,
			source,
		]),
	);
	const available = context.nearby.filter(
		(source) => !draft?.some((m) => m.activity_id === source.recording.id),
	);

	async function save(members: SessionMember[]) {
		if (saving) return;
		setSaving(true);
		setMessage("");
		try {
			setContext(
				await saveSession(
					anchor,
					revision,
					members,
					new AbortController().signal,
				),
			);
			setDraft(null);
			setAddId("");
			setMessage(members.length ? "Session saved." : "Session ungrouped.");
		} catch (error) {
			const problems: Record<string, string> = {
				session_revision_conflict:
					"Another edit was saved. Reload the page to see the latest session.",
				recording_already_grouped:
					"One of these recordings already belongs to a saved session.",
				recording_overlap:
					"These recordings overlap. Remove one before saving.",
				segment_source_changed:
					"A recording selection changed. Reload before editing its segments.",
			};
			setMessage(
				error instanceof ExplorerError
					? (problems[error.code] ??
							"Couldn’t save the session. Check the recording and segment bounds.")
					: "Couldn’t save the session.",
			);
		} finally {
			setSaving(false);
		}
	}

	return (
		<section id="session" className={panel} aria-label="Logical session">
			<h2 className={heading}>Session</h2>
			{session ? (
				<>
					{session.session.gaps_s && (
						<p className={hint}>
							Automatically grouped · Treadmill between two short runs ·{" "}
							{session.session.gaps_s.map(duration).join(" and ")} between
							recordings.
						</p>
					)}
					<Comparison value={session} />
					<ActivityTrainingLoad
						id={session.session.id}
						scope="session"
						revision={revision}
					/>
				</>
			) : (
				<p className={hint}>
					Use this recording on its own or group it with other parts of the same
					workout.
				</p>
			)}
			{draft ? (
				<div className="space-y-3">
					<ul className="space-y-3">
						{draft.map((member) => {
							const source = sources.get(member.activity_id);
							if (!source) return null;
							return (
								<SessionMemberEditor
									key={member.activity_id}
									source={source}
									member={member}
									onChange={(changed) =>
										setDraft(
											draft.map((item) =>
												item.activity_id === changed.activity_id
													? changed
													: item,
											),
										)
									}
									remove={
										member.activity_id === anchor
											? undefined
											: () =>
													setDraft(
														draft.filter(
															(item) => item.activity_id !== member.activity_id,
														),
													)
									}
								/>
							);
						})}
					</ul>
					<div className={controlRow}>
						<label className="grid gap-1 text-sm">
							Nearby recording
							<select
								className={field}
								value={addId}
								onChange={(e) => setAddId(e.target.value)}
							>
								<option value="">Choose a recording</option>
								{available.map(({ recording: r }) => (
									<option key={r.id} value={r.id}>
										{r.title} ·{" "}
										{new Date(r.start_at_utc).toLocaleTimeString([], {
											hour: "2-digit",
											minute: "2-digit",
										})}
										{r.indoor ? " · Indoor" : ""}
									</option>
								))}
							</select>
						</label>
						<button
							type="button"
							className={action}
							disabled={!addId || saving || draft.length >= 12}
							onClick={() => {
								setDraft([
									...draft,
									{ activity_id: addId, role: "other", segments: [] },
								]);
								setAddId("");
							}}
						>
							Add recording
						</button>
					</div>
					<div className={controlRow}>
						<button
							type="button"
							className={action}
							disabled={saving || draft.length === 0}
							onClick={() => save(draft)}
						>
							Save session
						</button>
						<button
							type="button"
							className={action}
							disabled={saving}
							onClick={() => {
								setDraft(null);
								setAddId("");
							}}
						>
							Cancel
						</button>
					</div>
				</div>
			) : (
				<div className={controlRow}>
					<button
						type="button"
						className={action}
						disabled={saving}
						onClick={() =>
							setDraft(
								session?.members ?? [
									{ activity_id: anchor, role: "main", segments: [] },
								],
							)
						}
					>
						{session ? "Edit session" : "Build session"}
					</button>
					{session && (
						<button
							type="button"
							className={action}
							disabled={saving}
							onClick={() => save([])}
						>
							Ungroup session
						</button>
					)}
					{revision > 0 && (
						<button
							type="button"
							className={action}
							aria-expanded={history}
							onClick={() => setHistory(!history)}
						>
							{history ? "Hide history" : "Session history"}
						</button>
					)}
				</div>
			)}
			{message && (
				<p className={hint} role="status">
					{message}
				</p>
			)}
			{history && <History key={revision} id={anchor} />}
		</section>
	);
}

export function SessionPanel({
	id,
	activity = false,
	annotationRevision = 0,
}: {
	id: string;
	activity?: boolean;
	annotationRevision?: number;
}) {
	const result = useRequest(
		useCallback(
			(signal) => {
				// A saved annotation can change both grouping evidence and effective RPE.
				void annotationRevision;
				return getSessionContext(id, activity, signal);
			},
			[id, activity, annotationRevision],
		),
	);
	if (result.phase === "loading")
		return (
			<p className={hint} role="status">
				Loading session…
			</p>
		);
	if (result.phase === "failed")
		return (
			<p className={hint}>
				Session data unavailable.{" "}
				<a className={link} href={location.href}>
					Retry
				</a>
			</p>
		);
	return (
		<SessionView key={`${id}:${annotationRevision}`} initial={result.data} />
	);
}

export function LegacySessionLink({ id }: { id?: string }) {
	const target = id
		? `/activities/${encodeURIComponent(id)}?view=session`
		: "/";
	useEffect(() => {
		window.location.replace(target);
	}, [target]);
	return (
		<a className={link} href={target}>
			Continue to Activities
		</a>
	);
}
