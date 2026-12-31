import { type FormEvent, useEffect, useRef, useState } from "react";
import { action, field } from "@/App.styles";
import {
	type PerformanceResult,
	ResultConflict,
	saveResult,
} from "@/api/explorer";
import * as styles from "@/Performance.styles";
import {
	capture,
	distanceName,
	draftFor,
	LADDER,
	type ResultDraft,
} from "@/performanceFormat";
import { RaceReview } from "@/RaceReview";

export type EditResult = { id: string; revision: number; draft: ResultDraft };

function distanceOption(metres: string) {
	return !metres || LADDER.some((distance) => String(distance) === metres)
		? metres
		: "custom";
}

export function PerformanceResultForm({
	edit,
	onSaved,
	onCancel,
}: {
	edit: EditResult;
	onSaved: (result: PerformanceResult) => void;
	onCancel: () => void;
}) {
	const [draft, setDraft] = useState(edit.draft);
	const [distance, setDistance] = useState(() =>
		distanceOption(edit.draft.metres),
	);
	const [revision, setRevision] = useState(edit.revision);
	const [latest, setLatest] = useState<PerformanceResult>();
	const [error, setError] = useState("");
	const [saving, setSaving] = useState(false);
	const pending = useRef<AbortController | null>(null);
	const eventName = useRef<HTMLInputElement>(null);
	const feedback = useRef<HTMLParagraphElement>(null);
	useEffect(() => {
		eventName.current?.focus();
		return () => pending.current?.abort();
	}, []);
	useEffect(() => {
		if (error) feedback.current?.focus();
	}, [error]);
	const update = <K extends keyof ResultDraft>(key: K, value: ResultDraft[K]) =>
		setDraft((old) => ({ ...old, [key]: value }));

	async function submit(event: FormEvent<HTMLFormElement>) {
		event.preventDefault();
		if (pending.current || latest) return;
		const fields = capture({
			...draft,
			metres: distance === "custom" ? draft.metres : distance,
		});
		if (!fields) {
			setError(
				"Enter a positive distance in metres and a valid finish time, such as 19:30 or 1:25:00.",
			);
			return;
		}
		const controller = new AbortController();
		pending.current = controller;
		setSaving(true);
		setError("");
		try {
			const saved = await saveResult(
				edit.id,
				revision,
				fields,
				controller.signal,
			);
			if (!controller.signal.aborted) onSaved(saved);
		} catch (error) {
			if (controller.signal.aborted) return;
			if (error instanceof ResultConflict) {
				setLatest(error.current);
				setError(
					"This result changed in another tab. Your draft has been kept.",
				);
			} else
				setError(
					"Couldn’t save the result. Check the fields and local backend. Your draft is still here.",
				);
		} finally {
			pending.current = null;
			if (!controller.signal.aborted) setSaving(false);
		}
	}

	return (
		<form className={styles.panel} onSubmit={submit}>
			<h2 className="mb-4 text-lg font-semibold">
				{revision ? "Edit result" : "Record a result"}
			</h2>
			<fieldset className="grid gap-4 sm:grid-cols-2" disabled={saving}>
				<label className={styles.input}>
					Event name
					<input
						className={field}
						required
						ref={eventName}
						maxLength={160}
						value={draft.event_name}
						onChange={(e) => update("event_name", e.target.value)}
					/>
				</label>
				<label className={styles.input}>
					Event date
					<input
						className={field}
						required
						type="date"
						value={draft.event_day}
						onChange={(e) => update("event_day", e.target.value)}
					/>
				</label>
				<label className={styles.input}>
					Result type
					<select
						className={field}
						value={draft.kind}
						onChange={(e) => update("kind", e.target.value)}
					>
						<option value="race">Race</option>
						<option value="trial">Time trial</option>
					</select>
				</label>
				<div className={styles.input}>
					<label className={styles.input}>
						Distance
						<select
							className={field}
							required
							value={distance}
							onChange={(e) => setDistance(e.target.value)}
						>
							<option value="">Choose distance</option>
							{LADDER.map((metres) => (
								<option key={metres} value={metres}>
									{metres === 21097.5
										? "Half marathon"
										: metres === 42195
											? "Marathon"
											: distanceName(metres)}
								</option>
							))}
							<option value="custom">Custom distance</option>
						</select>
					</label>
					{distance === "custom" && (
						<label className={styles.input}>
							Custom distance (m)
							<input
								className={field}
								required
								inputMode="decimal"
								value={draft.metres}
								onChange={(e) => update("metres", e.target.value)}
							/>
						</label>
					)}
				</div>
				<label className={styles.input}>
					Finish time
					<input
						className={field}
						required
						placeholder="19:30"
						value={draft.finish}
						onChange={(e) => update("finish", e.target.value)}
					/>
				</label>
				<label className={styles.input}>
					Timing basis
					<select
						className={field}
						value={draft.timing}
						onChange={(e) =>
							setDraft((old) => ({
								...old,
								timing: e.target.value,
								alternate: "",
							}))
						}
					>
						<option value="chip">Chip time</option>
						<option value="gun">Gun time</option>
						<option value="self_timed">Self-timed</option>
						<option value="unknown">Unknown</option>
					</select>
				</label>
				{(draft.timing === "chip" || draft.timing === "gun") && (
					<label className={styles.input}>
						{draft.timing === "chip"
							? "Gun time (optional)"
							: "Chip time (optional)"}
						<input
							className={field}
							value={draft.alternate}
							onChange={(e) => update("alternate", e.target.value)}
						/>
					</label>
				)}
				{draft.activity_id && (
					<div className={styles.secondary}>
						<a className="underline" href={`/activities/${draft.activity_id}`}>
							Linked recording
						</a>
						{" · "}
						<button
							type="button"
							className="underline"
							onClick={() => update("activity_id", null)}
						>
							Remove link
						</button>
					</div>
				)}
				<label className={styles.input}>
					Result reference (optional)
					<input
						className={field}
						maxLength={500}
						value={draft.reference ?? ""}
						onChange={(e) => update("reference", e.target.value)}
					/>
				</label>
				<RaceReview draft={draft} update={update} />
				<label className={styles.input}>
					Course and conditions
					<textarea
						className={field}
						maxLength={2000}
						value={draft.conditions ?? ""}
						onChange={(e) => update("conditions", e.target.value)}
					/>
				</label>
				<label className={styles.input}>
					Execution notes
					<textarea
						className={field}
						maxLength={4000}
						value={draft.notes ?? ""}
						onChange={(e) => update("notes", e.target.value)}
					/>
				</label>
			</fieldset>
			{error && (
				<p ref={feedback} tabIndex={-1} role="alert" className="mt-3 text-sm">
					{error}
				</p>
			)}
			<div className="mt-4 flex flex-wrap gap-2">
				{latest ? (
					<button
						className={action}
						type="button"
						onClick={() => {
							const current = draftFor(latest);
							setDraft(current);
							setDistance(distanceOption(current.metres));
							setRevision(latest.revision);
							setLatest(undefined);
							setError("");
						}}
					>
						Load latest revision
					</button>
				) : (
					<button className={action} disabled={saving} type="submit">
						{saving ? "Saving…" : "Save result"}
					</button>
				)}
				<button
					type="button"
					className={action}
					disabled={saving}
					onClick={onCancel}
				>
					Cancel
				</button>
			</div>
		</form>
	);
}
