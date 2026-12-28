import { useCallback, useId, useState } from "react";
import { action, field } from "@/App.styles";
import {
	getSessionEditor,
	getStream,
	type SessionMember,
	type SessionRole,
	type SessionSegment,
	type SessionSource,
	type Signal,
} from "@/api/explorer";
import { duration } from "@/format";
import { box, controlRow, hint } from "@/Session.styles";
import { SignalChart } from "@/SignalChart";
import { useRequest } from "@/useRequest";

const labels: Record<SessionRole, string> = {
	warmup: "Warm-up",
	main: "Main effort",
	work: "Work",
	recovery: "Recovery",
	cooldown: "Cool-down",
	other: "Other",
};
export const roleLabel = (role: SessionRole) => labels[role];

function RoleSelect({
	id,
	value,
	onChange,
}: {
	id: string;
	value: SessionRole;
	onChange: (role: SessionRole) => void;
}) {
	return (
		<select
			id={id}
			className={field}
			value={value}
			onChange={(e) => onChange(e.target.value as SessionRole)}
		>
			{Object.entries(labels).map(([role, label]) => (
				<option key={role} value={role}>
					{label}
				</option>
			))}
		</select>
	);
}

function SegmentSignal({
	source,
	ranges,
	historical = false,
}: {
	source: SessionSource;
	ranges: SessionSegment[];
	historical?: boolean;
}) {
	const [signal, setSignal] = useState<Signal>("pace");
	const { id, selection } = source.recording;
	const result = useRequest(
		useCallback(
			(request) => getStream(id, selection, signal, 0, request, historical),
			[id, selection, signal, historical],
		),
	);
	const title = signal === "pace" ? "Pace" : "Heart rate";
	const data = result.phase === "ready" ? result.data : null;
	const points = data?.smoothed_points?.length
		? data.smoothed_points
		: data?.points;
	return (
		<div>
			<label className={hint}>
				Signal{" "}
				<select
					className={field}
					value={signal}
					onChange={(e) => setSignal(e.target.value === "pace" ? "pace" : "hr")}
				>
					<option value="pace">Pace</option>
					<option value="hr">Heart rate</option>
				</select>
			</label>
			{result.phase === "loading" && <p className={hint}>Loading signal…</p>}
			{result.phase === "failed" && (
				<p className={hint}>Signal unavailable. You can still edit by time.</p>
			)}
			{data && points?.length ? (
				<SignalChart
					data={{ ...data, points }}
					windowSeconds={
						data.smoothed_points?.length
							? (data.smoothing_window_s ?? null)
							: null
					}
					title={title}
					unit={signal === "pace" ? "min/km" : "bpm"}
					format={
						signal === "pace" ? duration : (value) => String(Math.round(value))
					}
					ranges={ranges}
				/>
			) : null}
		</div>
	);
}

export function SegmentEditor({
	source,
	member,
	onChange,
}: {
	source: SessionSource;
	member: SessionMember;
	onChange: (segments: SessionSegment[]) => void;
}) {
	const [role, setRole] = useState<SessionRole>("work");
	const roleId = useId();
	const [lap, setLap] = useState("");
	const [start, setStart] = useState("");
	const [end, setEnd] = useState("");
	const [editing, setEditing] = useState<number | null>(null);
	const [archived, setArchived] = useState<SessionSegment | null>(null);
	const [busy, setBusy] = useState(false);
	const [message, setMessage] = useState("");
	const { id, selection } = source.recording;
	const result = useRequest(
		useCallback(
			(signal) => getSessionEditor(id, selection, signal),
			[id, selection],
		),
	);
	const laps = result.phase === "ready" ? result.data.laps : [];
	const current = (part: SessionSegment) =>
		part.selection === selection && part.processing_id === source.processing_id;

	function add(first: number, last: number, fromLap: number | null) {
		const rest = member.segments.filter((_, index) => index !== editing);
		if (rest.some((part) => part.start_s < last && part.end_s > first)) {
			setMessage("That range overlaps another segment.");
			return;
		}
		onChange(
			[
				...rest,
				{
					start_s: first,
					end_s: last,
					role,
					lap: fromLap,
					selection,
					processing_id: source.processing_id,
				},
			].sort((a, b) => a.start_s - b.start_s),
		);
		setMessage(`Segment set to ${duration(first)}–${duration(last)} elapsed.`);
		setEditing(null);
		setStart("");
		setEnd("");
		setLap("");
	}

	async function addCustom() {
		if (busy || start === "" || end === "") return;
		setBusy(true);
		setMessage("");
		try {
			const response = await getSessionEditor(
				id,
				selection,
				new AbortController().signal,
				{
					start_s: Number(start),
					end_s: Number(end),
				},
			);
			if (response.start_s !== null && response.end_s !== null)
				add(response.start_s, response.end_s, null);
		} catch {
			setMessage(
				"Couldn’t match both times to recorded samples. Check the times or choose a recorded lap.",
			);
		} finally {
			setBusy(false);
		}
	}

	return (
		<div className={box}>
			<SegmentSignal source={source} ranges={member.segments.filter(current)} />
			<p className={hint}>
				Once segments are added, only ranges marked Main effort or Work count
				toward the main effort for this recording.
			</p>
			{member.segments.length > 0 && (
				<ol className="space-y-1 text-sm">
					{member.segments.map((part, index) => (
						<li
							key={`${part.start_s}-${part.end_s}`}
							className="flex flex-wrap items-center gap-2"
						>
							<span>
								{roleLabel(part.role)} · {duration(part.start_s)}–
								{duration(part.end_s)}
								{part.lap === null ? "" : ` · Lap ${part.lap + 1}`}
							</span>
							{!current(part) && (
								<button
									type="button"
									className={action}
									onClick={() => setArchived(part)}
								>
									Inspect previous selection
								</button>
							)}
							<button
								type="button"
								className={action}
								disabled={busy}
								onClick={() => {
									setEditing(index);
									setStart(String(part.start_s));
									setEnd(String(part.end_s));
									setRole(part.role);
									setLap(
										current(part) && part.lap !== null ? String(part.lap) : "",
									);
								}}
							>
								Edit segment
							</button>
							<button
								type="button"
								className={action}
								disabled={busy}
								onClick={() => {
									onChange(
										member.segments.filter((_, position) => position !== index),
									);
									setEditing(null);
								}}
							>
								Remove segment
							</button>
						</li>
					))}
				</ol>
			)}
			{archived && (
				<div className={box}>
					<p className={hint}>
						Previous recording selection {archived.selection}
					</p>
					<SegmentSignal
						historical
						ranges={[archived]}
						source={{
							...source,
							recording: { ...source.recording, selection: archived.selection },
						}}
					/>
					<button
						type="button"
						className={action}
						onClick={() => setArchived(null)}
					>
						Close previous selection
					</button>
				</div>
			)}
			<div className={controlRow}>
				<label className="grid gap-1 text-sm" htmlFor={roleId}>
					Segment role
					<RoleSelect id={roleId} value={role} onChange={setRole} />
				</label>
				<label className="grid gap-1 text-sm">
					Recorded lap
					<select
						className={field}
						value={lap}
						onChange={(e) => setLap(e.target.value)}
					>
						<option value="">
							{laps.length ? "Choose a lap" : "No timed laps available"}
						</option>
						{laps.map((item) => (
							<option key={item.seq} value={item.seq}>
								Lap {item.seq + 1} · {duration(item.start_s)}–
								{duration(item.end_s)}
								{item.label ? ` · ${item.label}` : ""}
								{item.boundary_source === "lap_elapsed"
									? " · From lap duration"
									: ""}
							</option>
						))}
					</select>
				</label>
				<button
					type="button"
					className={action}
					disabled={busy || lap === ""}
					onClick={() => {
						const selected = laps.find((item) => String(item.seq) === lap);
						if (selected) add(selected.start_s, selected.end_s, selected.seq);
					}}
				>
					{editing === null ? "Add lap" : "Replace with lap"}
				</button>
			</div>
			<div className={controlRow}>
				<label className="grid gap-1 text-sm">
					Start seconds elapsed
					<input
						className={field}
						type="number"
						min="0"
						step="any"
						value={start}
						onChange={(e) => setStart(e.target.value)}
					/>
				</label>
				<label className="grid gap-1 text-sm">
					End seconds elapsed
					<input
						className={field}
						type="number"
						min="0"
						step="any"
						value={end}
						onChange={(e) => setEnd(e.target.value)}
					/>
				</label>
				<button
					type="button"
					className={action}
					disabled={busy || start === "" || end === ""}
					onClick={addCustom}
				>
					{editing === null ? "Add time range" : "Replace time range"}
				</button>
				{editing !== null && (
					<button
						className={action}
						type="button"
						onClick={() => setEditing(null)}
					>
						Cancel segment edit
					</button>
				)}
			</div>
			{message && (
				<p className={hint} role="status">
					{message}
				</p>
			)}
		</div>
	);
}

export function SessionMemberEditor({
	member,
	source,
	onChange,
	remove,
}: {
	member: SessionMember;
	source: SessionSource;
	onChange: (member: SessionMember) => void;
	remove?: () => void;
}) {
	const [showSegments, setShowSegments] = useState(false);
	const roleId = useId();
	return (
		<li className={box}>
			<p className="font-medium">{source.recording.title}</p>
			<div className={controlRow}>
				<label className="grid gap-1 text-sm" htmlFor={roleId}>
					Recording role
					<RoleSelect
						id={roleId}
						value={member.role}
						onChange={(role) => onChange({ ...member, role })}
					/>
				</label>
				<button
					type="button"
					className={action}
					aria-expanded={showSegments}
					onClick={() => setShowSegments(!showSegments)}
				>
					{showSegments
						? "Hide segments"
						: `Edit segments (${member.segments.length})`}
				</button>
				{remove ? (
					<button type="button" className={action} onClick={remove}>
						Remove recording
					</button>
				) : (
					<span className={hint}>Session anchor</span>
				)}
			</div>
			{showSegments && (
				<SegmentEditor
					source={source}
					member={member}
					onChange={(segments) => onChange({ ...member, segments })}
				/>
			)}
		</li>
	);
}
