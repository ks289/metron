import { useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import * as styles from "@/Assessments.styles";
import {
	type Assessment,
	type AssessmentFields,
	type AssessmentLink,
	type AssessmentObservation,
	type AssessmentTemplates,
	ExplorerError,
	getDetail,
	getPage,
	getResults,
	saveAssessment,
} from "@/api/explorer";
import { localDate } from "@/format";
import { resultLabel } from "@/performanceFormat";
import { useRequest } from "@/useRequest";

type ObservationDraft = Omit<
	AssessmentObservation,
	"value" | "sample_offset_s"
> & {
	key: string;
	value: string;
	sample: string;
};
type Range = { start: string; end: string };
type StageDraft = {
	key: string;
	label: string;
	bounds: Range;
	observations: ObservationDraft[];
};
const key = (): string => crypto.randomUUID();
const emptyRange = { start: "", end: "" };
const rangeDraft = (bounds: AssessmentFields["bounds"]): Range =>
	bounds
		? { start: String(bounds.start_s), end: String(bounds.end_s) }
		: emptyRange;
const observationDrafts = (rows: AssessmentObservation[]) =>
	rows.map(({ value, sample_offset_s, ...row }) => ({
		...row,
		key: key(),
		value: String(value),
		sample: sample_offset_s === null ? "" : String(sample_offset_s),
	}));
const observations = (rows: ObservationDraft[]): AssessmentObservation[] =>
	rows.flatMap((row) =>
		row.value.trim()
			? [
					{
						metric: row.metric,
						unit: row.unit,
						value: Number(row.value),
						source: row.source,
						observed_on: row.observed_on || null,
						sample_offset_s: row.sample.trim() ? Number(row.sample) : null,
						notes: row.notes?.trim() || null,
					},
				]
			: [],
	);
function bounds(range: Range): AssessmentFields["bounds"] {
	if (!range.start && !range.end) return null;
	if (!range.start || !range.end || Number(range.start) >= Number(range.end))
		throw Error("Enter both recording offsets with the end after the start.");
	return { start_s: Number(range.start), end_s: Number(range.end) };
}

function RangeFields({
	value,
	onChange,
}: {
	value: Range;
	onChange: (value: Range) => void;
}) {
	return (
		<div className={styles.fields}>
			<label className={styles.label}>
				Recording start (elapsed s)
				<input
					type="number"
					className={field}
					min="0"
					step="any"
					value={value.start}
					onChange={(e) => onChange({ ...value, start: e.target.value })}
				/>
			</label>
			<label className={styles.label}>
				Recording end (elapsed s)
				<input
					type="number"
					className={field}
					min="0"
					step="any"
					value={value.end}
					onChange={(e) => onChange({ ...value, end: e.target.value })}
				/>
			</label>
		</div>
	);
}

function Observations({
	rows,
	onChange,
	settings,
	suggestions,
}: {
	rows: ObservationDraft[];
	onChange: (value: ObservationDraft[]) => void;
	settings: AssessmentTemplates;
	suggestions: string[];
}) {
	const add = (names: string[]) =>
		onChange([
			...rows,
			...names.flatMap((name) => {
				const m = settings.metrics.find((metric) => metric.key === name);
				return m
					? [
							{
								key: key(),
								metric: m.key,
								unit: m.units[0],
								value: "",
								sample: "",
								source: "athlete_reported",
								notes: null,
								observed_on: null,
							},
						]
					: [];
			}),
		]);
	const update = (id: string, changes: Partial<ObservationDraft>) =>
		onChange(rows.map((r) => (r.key === id ? { ...r, ...changes } : r)));
	return (
		<div className="space-y-3">
			{rows.map((row, index) => (
				<fieldset className={styles.group} key={row.key}>
					<legend className={styles.muted}>Observation {index + 1}</legend>
					<div className={styles.fields}>
						<label className={styles.label}>
							Measurement
							<select
								className={field}
								value={row.metric}
								onChange={(e) => {
									const metric = settings.metrics.find(
										(m) => m.key === e.target.value,
									);
									if (metric)
										update(row.key, {
											metric: metric.key,
											unit: metric.units[0],
											sample: "",
										});
								}}
							>
								{settings.metrics.map((m) => (
									<option key={m.key} value={m.key}>
										{m.label}
									</option>
								))}
							</select>
						</label>
						<label className={styles.label}>
							Value
							<input
								type="number"
								className={field}
								step="any"
								value={row.value}
								onChange={(e) => update(row.key, { value: e.target.value })}
							/>
						</label>
						<label className={styles.label}>
							Unit
							<select
								className={field}
								value={row.unit}
								onChange={(e) => update(row.key, { unit: e.target.value })}
							>
								{settings.metrics
									.find((m) => m.key === row.metric)
									?.units.map((unit) => (
										<option key={unit}>{unit}</option>
									))}
							</select>
						</label>
						<label className={styles.label}>
							Source
							<select
								className={field}
								value={row.source}
								onChange={(e) => update(row.key, { source: e.target.value })}
							>
								<option value="athlete_reported">Athlete reported</option>
								<option value="lab_reported">Lab reported</option>
								<option value="garmin_reported">
									Garmin estimate reported by athlete
								</option>
							</select>
						</label>
						<label className={styles.label}>
							Original measurement date
							<input
								type="date"
								className={field}
								value={row.observed_on ?? ""}
								onChange={(e) =>
									update(row.key, { observed_on: e.target.value })
								}
							/>
						</label>
						{row.metric === "lactate" && (
							<label className={styles.label}>
								Sample timing (s relative to stage end)
								<input
									type="number"
									step="any"
									className={field}
									value={row.sample}
									onChange={(e) => update(row.key, { sample: e.target.value })}
								/>
							</label>
						)}
						<label className={styles.label}>
							Measurement note
							<input
								maxLength={4000}
								className={field}
								value={row.notes ?? ""}
								onChange={(e) => update(row.key, { notes: e.target.value })}
							/>
						</label>
						<button
							className={action}
							type="button"
							onClick={() => onChange(rows.filter((r) => r.key !== row.key))}
						>
							Remove observation {index + 1}
						</button>
					</div>
				</fieldset>
			))}
			<div className={styles.fields}>
				<button
					className={action}
					type="button"
					onClick={() => add([suggestions[0] ?? "pace"])}
				>
					Add observation
				</button>
				{rows.length === 0 && suggestions.length > 1 && (
					<button
						className={action}
						type="button"
						onClick={() => add(suggestions)}
					>
						Add template fields
					</button>
				)}
			</div>
		</div>
	);
}

export function AssessmentEditor({
	current,
	activity,
	settings,
	onSaved,
	onCancel,
}: {
	current: Assessment | null;
	activity: string | null;
	settings: AssessmentTemplates;
	onSaved: (r: Assessment) => void;
	onCancel: () => void;
}) {
	const [identity] = useState(() => current?.assessment_id ?? key());
	const [family, setFamily] = useState(current?.family ?? "field_threshold");
	const [recording, setRecording] = useState<AssessmentLink | null>(
		current?.recording ?? null,
	);
	const [race, setRace] = useState<AssessmentLink | null>(
		current?.race ?? null,
	);
	const [range, setRange] = useState(rangeDraft(current?.bounds ?? null));
	const [measurements, setMeasurements] = useState(() =>
		observationDrafts(current?.observations ?? []),
	);
	const [stages, setStages] = useState<StageDraft[]>(
		() =>
			current?.stages.map((s) => ({
				key: key(),
				label: s.label,
				bounds: rangeDraft(s.bounds),
				observations: observationDrafts(s.observations),
			})) ?? [],
	);
	const [pending, setPending] = useState(false);
	const [feedback, setFeedback] = useState("");
	const recently = useRequest(
		useCallback((signal) => getPage("limit=30", signal), []),
	);
	const timed = useRequest(getResults);
	const linked = useRequest(
		useCallback(
			(signal) =>
				activity ? getDetail(activity, signal) : Promise.resolve(null),
			[activity],
		),
	);
	const prefill = linked.phase === "ready" ? linked.data?.recording : null;
	const recordings = recently.phase === "ready" ? recently.data.items : [];
	const [prefillCleared, clearPrefill] = useState(false);
	const chosen =
		recording ??
		(!prefillCleared && prefill
			? { id: prefill.id, revision: prefill.selection }
			: null);
	const chosenTitle =
		prefill?.id === chosen?.id
			? prefill?.title
			: (recordings.find((r) => r.id === chosen?.id)?.title ??
				current?.recording_evidence?.title);
	const races =
		timed.phase === "ready"
			? timed.data.items.filter((r) => r.timing !== "unknown")
			: [];
	const template = settings.templates.find((t) => t.family === family);
	const suggestions = template?.suggested ?? [];
	const patchStage = (id: string, changes: Partial<StageDraft>) =>
		setStages((rows) =>
			rows.map((s) => (s.key === id ? { ...s, ...changes } : s)),
		);
	return (
		<form
			className={styles.panel}
			onSubmit={async (event) => {
				event.preventDefault();
				if (pending) return;
				const data = new FormData(event.currentTarget);
				const get = (name: string) => String(data.get(name) ?? "").trim();
				setPending(true);
				setFeedback("");
				try {
					const entry: AssessmentFields = {
						name: get("name"),
						day: get("day"),
						family,
						protocol: get("protocol") || null,
						protocol_version: get("protocol_version") || null,
						conditions: get("conditions") || null,
						notes: get("notes") || null,
						recording: chosen,
						race,
						bounds: bounds(range),
						observations: observations(measurements),
						stages: stages.map((s) => ({
							label: s.label.trim(),
							bounds: bounds(s.bounds),
							observations: observations(s.observations),
						})),
					};
					onSaved(
						await saveAssessment(
							identity,
							current?.revision ?? 0,
							entry,
							new AbortController().signal,
						),
					);
				} catch (error) {
					setFeedback(
						error instanceof ExplorerError
							? error.status === 409
								? "The assessment or its selected evidence changed. Reload before saving a new revision."
								: error.code === "assessment_range_outside_recording"
									? "Enter recording offsets within the activity’s elapsed time."
									: "Check measurement units, values, stage order and linked evidence."
							: error instanceof Error && error.message.startsWith("Enter both")
								? error.message
								: "Could not save the assessment. Try again.",
					);
				} finally {
					setPending(false);
				}
			}}
		>
			<h2 className="text-lg font-semibold">
				{current ? "Edit assessment" : "Record assessment"}
			</h2>
			<div className={styles.fields}>
				<label className={styles.label}>
					Assessment name
					<input
						className={field}
						name="name"
						required
						maxLength={160}
						defaultValue={current?.name ?? ""}
					/>
				</label>
				<label className={styles.label}>
					Assessment date
					<input
						className={field}
						name="day"
						type="date"
						required
						key={prefill?.local_date ?? "date"}
						defaultValue={
							current?.day ?? prefill?.local_date ?? localDate(new Date())
						}
					/>
				</label>
				<label className={styles.label}>
					Assessment type
					<select
						className={field}
						value={family}
						onChange={(e) => setFamily(e.target.value)}
					>
						{settings.templates.map((t) => (
							<option key={t.family} value={t.family}>
								{t.label}
							</option>
						))}
					</select>
				</label>
				<label className={styles.label}>
					Protocol name
					<input
						className={field}
						name="protocol"
						maxLength={160}
						defaultValue={current?.protocol ?? ""}
						placeholder="Optional, including custom protocols"
					/>
				</label>
				<label className={styles.label}>
					Protocol version
					<input
						className={field}
						name="protocol_version"
						maxLength={160}
						defaultValue={current?.protocol_version ?? ""}
					/>
				</label>
			</div>
			<div className={styles.fields}>
				<label className={styles.label}>
					Linked recording
					<select
						className={field}
						value={chosen ? `${chosen.id}:${chosen.revision}` : ""}
						onChange={(e) => {
							clearPrefill(true);
							const row = recordings.find(
								(r) => `${r.id}:${r.selection}` === e.target.value,
							);
							if (!e.target.value) {
								setRecording(null);
								setRange(emptyRange);
								setStages((list) =>
									list.map((s) => ({ ...s, bounds: emptyRange })),
								);
							} else if (row)
								setRecording({ id: row.id, revision: row.selection });
						}}
					>
						<option value="">None</option>
						{chosen &&
							!recordings.some(
								(r) => r.id === chosen.id && r.selection === chosen.revision,
							) && (
								<option value={`${chosen.id}:${chosen.revision}`}>
									{chosenTitle ?? "Pinned recording"} · selection{" "}
									{chosen.revision}
								</option>
							)}
						{recordings.map((r) => (
							<option key={r.id} value={`${r.id}:${r.selection}`}>
								{r.local_date ?? ""} {r.title} · selection {r.selection}
							</option>
						))}
					</select>
				</label>
				<label className={styles.label}>
					Linked timed result
					<select
						className={field}
						value={race ? `${race.id}:${race.revision}` : ""}
						onChange={(e) => {
							const row = races.find(
								(r) => `${r.result_id}:${r.revision}` === e.target.value,
							);
							setRace(
								row ? { id: row.result_id, revision: row.revision } : null,
							);
						}}
					>
						<option value="">None</option>
						{race &&
							!races.some(
								(r) => r.result_id === race.id && r.revision === race.revision,
							) && (
								<option value={`${race.id}:${race.revision}`}>
									{current?.race_evidence?.event_name ?? "Pinned result"} ·
									revision {race.revision}
								</option>
							)}
						{races.map((r) => (
							<option key={r.result_id} value={`${r.result_id}:${r.revision}`}>
								{resultLabel(r)} · revision {r.revision}
							</option>
						))}
					</select>
				</label>
			</div>
			{activity && linked.phase === "failed" && (
				<p role="status">
					The activity could not be prefilled. Reopen this form from the
					recording or save a standalone assessment.
				</p>
			)}
			<p className={styles.muted}>
				For an older recording, open the assessment form from that activity.
			</p>
			{chosen && <RangeFields value={range} onChange={setRange} />}
			<div className={styles.fields}>
				<label className={styles.label}>
					Conditions
					<textarea
						className={field}
						name="conditions"
						maxLength={4000}
						defaultValue={current?.conditions ?? ""}
					/>
				</label>
				<label className={styles.label}>
					Protocol details and notes
					<textarea
						className={field}
						name="notes"
						maxLength={4000}
						defaultValue={current?.notes ?? ""}
					/>
				</label>
			</div>
			<fieldset className={styles.group}>
				<legend className="font-medium">Whole-assessment observations</legend>
				<Observations
					rows={measurements}
					onChange={setMeasurements}
					settings={settings}
					suggestions={suggestions}
				/>
			</fieldset>
			{stages.map((stage, i) => (
				<fieldset className={styles.group} key={stage.key}>
					<legend className="font-medium">Stage {i + 1}</legend>
					<label className={styles.label}>
						Stage label
						<input
							required
							maxLength={160}
							className={field}
							value={stage.label}
							onChange={(e) => patchStage(stage.key, { label: e.target.value })}
						/>
					</label>
					{chosen && (
						<RangeFields
							value={stage.bounds}
							onChange={(value) => patchStage(stage.key, { bounds: value })}
						/>
					)}
					<Observations
						rows={stage.observations}
						onChange={(value) => patchStage(stage.key, { observations: value })}
						settings={settings}
						suggestions={suggestions}
					/>
					<button
						type="button"
						className={action}
						onClick={() =>
							setStages((list) => list.filter((s) => s.key !== stage.key))
						}
					>
						Remove stage {i + 1}
					</button>
				</fieldset>
			))}
			{feedback && <p role="alert">{feedback}</p>}
			<div className={styles.fields}>
				<button
					className={action}
					type="button"
					onClick={() =>
						setStages((list) => [
							...list,
							{
								key: key(),
								label: `Stage ${list.length + 1}`,
								bounds: emptyRange,
								observations: [],
							},
						])
					}
				>
					Add stage
				</button>
				<button
					className={action}
					type="submit"
					disabled={pending || Boolean(activity && linked.phase === "loading")}
				>
					{pending ? "Saving…" : "Save assessment"}
				</button>
				<button className={action} type="button" onClick={onCancel}>
					Cancel
				</button>
			</div>
		</form>
	);
}
