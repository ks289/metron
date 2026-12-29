import {
	type FormEvent,
	useCallback,
	useEffect,
	useId,
	useRef,
	useState,
} from "react";
import * as styles from "@/ActivityNotes.styles";
import { action, field } from "@/App.styles";
import {
	type Annotation,
	AnnotationConflict,
	type AnnotationFields,
	type Detail,
	getAnnotation,
	getAnnotationHistory,
	saveAnnotation,
} from "@/api/explorer";
import { useRequest } from "@/useRequest";

type Garmin = {
	description: string | null;
	connectEffort: number | null;
	fitEffort: number | null;
};
type Draft = { note: string; purpose: string; rpe: string };
const fieldsOf = (entry: Annotation): Draft => ({
	note: entry.note ?? "",
	purpose: entry.purpose ?? "",
	rpe: entry.rpe === null ? "" : String(entry.rpe),
});

type PurposePicker = {
	purpose?: Detail["purpose"];
	purposeOptions?: string[] | null;
	onPurposeChange?: () => void;
	onSaved?: () => void;
};

export function ActivityNotes({
	id,
	garmin,
	...picker
}: { id: string; garmin: Garmin } & PurposePicker) {
	const result = useRequest(
		useCallback((signal) => getAnnotation(id, signal), [id]),
	);
	const heading = useId();
	return (
		<section className={styles.panel} aria-labelledby={heading}>
			<h2 id={heading} className="mb-3 text-lg font-semibold">
				Notes and effort
			</h2>
			{garmin.description && (
				<div className="mb-4">
					<h3 className="text-sm font-medium text-muted">Garmin description</h3>
					<p className={styles.note}>{garmin.description}</p>
				</div>
			)}
			{result.phase === "ready" ? (
				<Editor
					key={id}
					id={id}
					initial={result.data}
					garmin={garmin}
					{...picker}
				/>
			) : (
				<>
					<GarminEffort garmin={garmin} />
					{result.phase === "loading" ? (
						<p role="status">Loading your notes…</p>
					) : (
						<p className="text-sm text-muted" role="status">
							Local notes are unavailable. Check the local backend and{" "}
							<a className="underline" href={location.href}>
								reload
							</a>
							.
						</p>
					)}
				</>
			)}
		</section>
	);
}

function GarminEffort({ garmin }: { garmin: Garmin }) {
	return (
		<>
			{garmin.connectEffort !== null && (
				<p className="text-sm text-muted">
					Garmin effort code {garmin.connectEffort} (Connect source scale)
				</p>
			)}
			{garmin.fitEffort !== null && (
				<p className="text-sm text-muted">
					Garmin FIT effort code {garmin.fitEffort} (source scale)
				</p>
			)}
		</>
	);
}

function Editor({
	id,
	initial,
	garmin,
	purpose,
	purposeOptions,
	onPurposeChange,
	onSaved,
}: {
	id: string;
	initial: Annotation;
	garmin: Garmin;
} & PurposePicker) {
	const [current, setCurrent] = useState(initial);
	const [draft, setDraft] = useState<Draft | null>(null);
	const [historyOpen, setHistoryOpen] = useState(false);
	const [conflict, setConflict] = useState(false);
	const [saving, setSaving] = useState(false);
	const [message, setMessage] = useState("");
	const [failed, setFailed] = useState(false);
	const request = useRef<AbortController | null>(null);
	const editButton = useRef<HTMLButtonElement>(null);
	const noteField = useRef<HTMLTextAreaElement>(null);
	const feedback = useRef<HTMLParagraphElement>(null);
	const heading = useId();
	const editing = draft !== null;
	useEffect(() => () => request.current?.abort(), []);
	useEffect(() => {
		if (editing) noteField.current?.focus();
	}, [editing]);
	useEffect(() => {
		if (conflict || failed) feedback.current?.focus();
	}, [conflict, failed]);

	function edit(values: Annotation) {
		setDraft(fieldsOf(values));
		setConflict(false);
		setFailed(false);
		setMessage("");
	}
	function reset(text: string) {
		setDraft(null);
		setConflict(false);
		setFailed(false);
		setMessage(text);
		editButton.current?.focus();
	}

	async function submit(event: FormEvent<HTMLFormElement>) {
		event.preventDefault();
		if (!draft || request.current || conflict) return;
		const controller = new AbortController();
		request.current = controller;
		setSaving(true);
		setFailed(false);
		setMessage("");
		const fields: AnnotationFields = {
			note: draft.note,
			purpose: draft.purpose,
			rpe: draft.rpe === "" ? null : Number(draft.rpe),
		};
		try {
			const saved = await saveAnnotation(
				id,
				current.revision,
				fields,
				controller.signal,
			);
			if (controller.signal.aborted) return;
			setCurrent(saved);
			if (saved.purpose !== current.purpose) onPurposeChange?.();
			if (saved.rpe !== current.rpe || saved.purpose !== current.purpose)
				onSaved?.();
			reset("Notes saved.");
		} catch (error) {
			if (controller.signal.aborted) return;
			if (error instanceof AnnotationConflict) {
				setCurrent(error.current);
				if (error.current.purpose !== current.purpose) onPurposeChange?.();
				setConflict(true);
				setMessage(
					"Another tab saved a newer revision. Review the saved values above and choose how to continue.",
				);
			} else {
				setFailed(true);
				setMessage("Couldn’t save. Your draft is still here.");
			}
		} finally {
			request.current = null;
			if (!controller.signal.aborted) setSaving(false);
		}
	}

	return (
		<>
			<div className="mb-4 border-l-2 border-line pl-3">
				<h3 className="text-sm font-medium text-muted">
					{garmin.description ? "Your appended note" : "Your note"}
				</h3>
				<p className={styles.note}>{current.note ?? "No local note yet."}</p>
			</div>
			<dl className="mb-2 grid gap-3 sm:grid-cols-2">
				<div>
					<dt className="text-xs text-muted">Intended purpose</dt>
					<dd className="wrap-anywhere">
						{current.purpose ?? purpose?.suggested ?? "Unspecified"}
					</dd>
					{current.purpose ? (
						<dd className="text-xs text-muted">Your choice</dd>
					) : purpose?.suggested ? (
						<dd className="text-xs text-muted">
							Suggested from{" "}
							{purpose.reason === "garmin_title"
								? "the Garmin title"
								: purpose.reason === "title_repeat_notation"
									? "repeat notation in the Garmin title"
									: purpose.reason === "fit_work_and_recovery"
										? "FIT work and recovery steps"
										: "the workout analysis"}
						</dd>
					) : null}
				</div>
				<div>
					<dt className="text-xs text-muted">Displayed effort</dt>
					<dd className="font-medium">
						{current.rpe !== null ? (
							`${current.rpe}/10 · Your override`
						) : garmin.connectEffort !== null || garmin.fitEffort !== null ? (
							<GarminEffort garmin={garmin} />
						) : (
							"Unavailable"
						)}
					</dd>
				</div>
			</dl>
			{current.rpe !== null && <GarminEffort garmin={garmin} />}
			<div className="mt-4 flex flex-wrap gap-3">
				<button
					type="button"
					ref={editButton}
					className={action}
					onClick={() => {
						if (draft) noteField.current?.focus();
						else edit(current);
					}}
				>
					{draft ? "Focus editor" : "Edit notes and effort"}
				</button>
				{current.revision > 0 && (
					<button
						type="button"
						className={action}
						aria-expanded={historyOpen}
						onClick={() => setHistoryOpen(!historyOpen)}
					>
						Revision history
					</button>
				)}
			</div>
			{message && (
				<p
					ref={feedback}
					tabIndex={-1}
					className="mt-3 text-sm"
					role={failed || conflict ? "alert" : "status"}
				>
					{message}
				</p>
			)}
			{draft && (
				<form
					onSubmit={submit}
					className="mt-4 grid gap-4"
					aria-labelledby={heading}
				>
					<h3 id={heading} className="font-medium">
						Edit local annotation
					</h3>
					<fieldset disabled={saving} className="grid gap-3">
						<label className={styles.label}>
							{garmin.description
								? "Append to Garmin description"
								: "Local note"}
							<textarea
								ref={noteField}
								className={field}
								rows={4}
								maxLength={4000}
								value={draft.note}
								onChange={(event) =>
									setDraft({ ...draft, note: event.target.value })
								}
							/>
						</label>
						<label className={styles.label}>
							Intended purpose
							<select
								className={field}
								value={draft.purpose}
								onChange={(event) =>
									setDraft({ ...draft, purpose: event.target.value })
								}
							>
								<option value="">
									{purpose?.suggested
										? `Use suggestion · ${purpose.suggested}`
										: "Automatic · no suggestion"}
								</option>
								{draft.purpose && !purposeOptions?.includes(draft.purpose) && (
									<option value={draft.purpose}>
										{draft.purpose} (previous entry)
									</option>
								)}
								{purposeOptions?.map((option) => (
									<option key={option}>{option}</option>
								))}
							</select>
						</label>
						<label className={styles.label}>
							Override effort (1–10)
							<input
								className={`${field} max-w-28`}
								type="number"
								min="1"
								max="10"
								step="1"
								value={draft.rpe}
								onChange={(event) =>
									setDraft({ ...draft, rpe: event.target.value })
								}
							/>
						</label>
						<p className="text-xs text-muted">
							Leave effort blank to clear your override.
						</p>
					</fieldset>
					<div className="flex flex-wrap gap-2">
						{conflict ? (
							<>
								<button
									className={action}
									type="button"
									onClick={() => edit(current)}
								>
									Use latest values
								</button>
								<button
									className={action}
									type="button"
									onClick={() => {
										setConflict(false);
										setMessage(
											"Draft kept. Save to replace the latest local values.",
										);
										noteField.current?.focus();
									}}
								>
									Keep my draft
								</button>
							</>
						) : (
							<button className={action} type="submit" disabled={saving}>
								{saving ? "Saving…" : "Save"}
							</button>
						)}
						<button
							className={action}
							type="button"
							disabled={saving}
							onClick={() => reset("")}
						>
							Cancel
						</button>
					</div>
				</form>
			)}
			{historyOpen && (
				<History
					key={current.revision}
					id={id}
					onPick={edit}
					canPick={!saving}
				/>
			)}
		</>
	);
}

function History({
	id,
	onPick,
	canPick,
}: {
	id: string;
	onPick: (row: Annotation) => void;
	canPick: boolean;
}) {
	const [before, setBefore] = useState<number | null>(null);
	const result = useRequest(
		useCallback(
			(signal) => getAnnotationHistory(id, before, signal),
			[id, before],
		),
	);
	return (
		<div className="mt-4 space-y-2">
			{result.phase === "loading" && (
				<p role="status">Loading revision history…</p>
			)}
			{result.phase === "failed" && (
				<p role="alert">Revision history is unavailable.</p>
			)}
			{result.phase === "ready" && (
				<>
					<ol className="space-y-3">
						{result.data.items.map((row) => (
							<li key={row.revision} className="rounded border border-line p-3">
								<p className="text-sm font-medium">
									Revision {row.revision}
									{row.saved_at && (
										<>
											{" "}
											·{" "}
											<time dateTime={row.saved_at}>
												{new Date(row.saved_at).toLocaleString()}
											</time>
										</>
									)}
								</p>
								<p className={styles.note}>{row.note ?? "Note cleared"}</p>
								<p className="text-sm text-muted">
									Purpose: {row.purpose ?? "unspecified"} · Effort:{" "}
									{row.rpe === null ? "no override" : `${row.rpe}/10`}
								</p>
								<button
									type="button"
									className={`${action} mt-2`}
									disabled={!canPick}
									onClick={() => onPick(row)}
								>
									Use revision {row.revision} as draft
								</button>
							</li>
						))}
					</ol>
					{before !== null && (
						<button
							type="button"
							className={action}
							onClick={() => setBefore(null)}
						>
							Latest revisions
						</button>
					)}
					{result.data.next_before !== null && (
						<button
							type="button"
							className={action}
							onClick={() => setBefore(result.data.next_before)}
						>
							Older revisions
						</button>
					)}
				</>
			)}
		</div>
	);
}
