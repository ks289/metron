import { useCallback, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import { AssessmentEditor } from "@/AssessmentEditor";
import * as styles from "@/Assessments.styles";
import {
	type Assessment,
	type AssessmentObservation,
	type AssessmentTemplates,
	compareAssessments,
	getAssessmentHistory,
	getAssessments,
	getAssessmentTemplates,
} from "@/api/explorer";
import { resultLabel } from "@/performanceFormat";
import { useRequest } from "@/useRequest";

const sources: Record<string, string> = {
	athlete_reported: "Athlete reported",
	lab_reported: "Lab reported",
	garmin_reported: "Garmin estimate reported by athlete",
	recording: "Selected recording",
};

function Observed({
	rows,
	settings,
}: {
	rows: AssessmentObservation[];
	settings: AssessmentTemplates;
}) {
	return rows.length > 0 ? (
		<dl className="space-y-1">
			{rows.map((row, i) => (
				<div
					// biome-ignore lint/suspicious/noArrayIndexKey: Observation order is fixed within a displayed revision.
					key={`${row.metric}:${i}`}
					className="flex flex-wrap items-baseline gap-x-2 text-sm"
				>
					<dt className="font-medium">
						{settings.metrics.find((m) => m.key === row.metric)?.label ??
							row.metric}
					</dt>
					<dd>
						{Number(row.value.toFixed(4))} {row.unit} ·{" "}
						{sources[row.source] ?? row.source}
						{row.observed_on && ` · ${row.observed_on}`}
						{row.sample_offset_s !== null &&
							` · Sample offset ${row.sample_offset_s} s`}
						{row.notes && ` · ${row.notes}`}
					</dd>
				</div>
			))}
		</dl>
	) : (
		<p className={styles.muted}>No values recorded.</p>
	);
}

function Evidence({
	record,
	settings,
}: {
	record: Assessment;
	settings: AssessmentTemplates;
}) {
	const r = record.recording_evidence;
	return (
		<div className="space-y-3">
			<p className={styles.muted}>
				{record.protocol ?? "Protocol unspecified"}
				{record.protocol_version &&
					` · Protocol version ${record.protocol_version}`}
				{" · "}
				{record.template_version} · Revision {record.revision}
			</p>
			{record.conditions && <p>{record.conditions}</p>}
			{record.notes && <p className="whitespace-pre-wrap">{record.notes}</p>}
			{record.recording && r && (
				<p>
					<a
						className={styles.link}
						href={`/activities/${record.recording.id}`}
					>
						{r.title}
					</a>
					{" · "}Saved selection {record.recording.revision}
					{record.bounds &&
						` · Elapsed offsets ${record.bounds.start_s}–${record.bounds.end_s} s`}
				</p>
			)}
			{record.race_evidence && (
				<p>
					Linked timed result · {resultLabel(record.race_evidence)} · Revision{" "}
					{record.race_evidence.revision}
					{record.race_evidence.activity_id && (
						<>
							{" "}
							·{" "}
							<a
								className={styles.link}
								href={`/activities/${record.race_evidence.activity_id}`}
							>
								Open race activity
							</a>
						</>
					)}
				</p>
			)}
			<Observed
				rows={[...record.observations, ...(r?.observations ?? [])]}
				settings={settings}
			/>
			{record.stages.map((stage, i) => (
				// biome-ignore lint/suspicious/noArrayIndexKey: Stage position is part of the protocol.
				<section className={styles.group} key={`${i}:${stage.label}`}>
					<h4 className="font-medium">{stage.label}</h4>
					{stage.bounds && (
						<p className={styles.muted}>
							Elapsed offsets {stage.bounds.start_s}–{stage.bounds.end_s} s
						</p>
					)}
					<Observed
						rows={[...stage.observations, ...(r?.stages[i] ?? [])]}
						settings={settings}
					/>
				</section>
			))}
		</div>
	);
}

function Revisions({
	record,
	settings,
}: {
	record: Assessment;
	settings: AssessmentTemplates;
}) {
	const [before, setBefore] = useState<number | null>(record.revision);
	const data = useRequest(
		useCallback(
			(signal) => getAssessmentHistory(record.assessment_id, before, signal),
			[record.assessment_id, before],
		),
	);
	if (data.phase === "loading")
		return <p role="status">Loading earlier revisions…</p>;
	if (data.phase === "failed")
		return <p role="status">Earlier revisions unavailable.</p>;
	return (
		<>
			{data.data.items.map((item) => (
				<details className={styles.group} key={item.revision}>
					<summary>
						Revision {item.revision} · {item.name}
					</summary>
					<Evidence record={item} settings={settings} />
				</details>
			))}
			{data.data.next_before !== null && (
				<button
					className={action}
					type="button"
					onClick={() => setBefore(data.data.next_before)}
				>
					Older revisions
				</button>
			)}
			{before !== record.revision && (
				<button
					className={action}
					type="button"
					onClick={() => setBefore(record.revision)}
				>
					Latest earlier revisions
				</button>
			)}
		</>
	);
}

function Comparison({
	first,
	second,
}: {
	first: Assessment;
	second: Assessment;
}) {
	const a = first.assessment_id,
		b = second.assessment_id,
		revA = first.revision,
		revB = second.revision;
	const data = useRequest(
		useCallback(
			(signal) =>
				compareAssessments(
					{ id: a, revision: revA },
					{ id: b, revision: revB },
					signal,
				),
			[a, b, revA, revB],
		),
	);
	if (data.phase === "loading")
		return <p role="status">Comparing observations…</p>;
	if (data.phase === "failed")
		return <p role="status">Comparison unavailable.</p>;
	const show = (items: (typeof data.data.rows)[number]["first"]) =>
		items.length
			? items.map((v, i) => (
					// biome-ignore lint/suspicious/noArrayIndexKey: Comparison rows are static within the selected revisions.
					<div key={i}>
						{Number(v.value.toFixed(3))} {v.unit} ·{" "}
						{sources[v.source] ?? v.source}
						{v.original_unit !== v.unit &&
							` (reported ${v.original_value} ${v.original_unit})`}
						{v.sample_offset_s !== null &&
							` · Sample offset ${v.sample_offset_s} s`}
					</div>
				))
			: "Unavailable";
	return (
		<section className={styles.panel} aria-label="Assessment comparison">
			<h2 className="font-semibold">Assessment comparison</h2>
			{data.data.qualifications.length > 0 && (
				<ul className={styles.muted}>
					{data.data.qualifications.map((q) => (
						<li key={q}>{q}</li>
					))}
				</ul>
			)}
			{data.data.rows.length > 0 ? (
				<div className={styles.tableFrame}>
					<table className={table}>
						<thead>
							<tr>
								<th className={cell}>Observation</th>
								<th className={cell}>
									{first.name} · {first.day}
								</th>
								<th className={cell}>
									{second.name} · {second.day}
								</th>
							</tr>
						</thead>
						<tbody>
							{data.data.rows.map((row) => (
								<tr key={row.label}>
									<th scope="row" className={cell}>
										{row.label}
									</th>
									<td className={cell}>{show(row.first)}</td>
									<td className={cell}>{show(row.second)}</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			) : (
				<p>No observations to compare.</p>
			)}
		</section>
	);
}

export function Assessments() {
	const initial = new URLSearchParams(window.location.search).get("activity");
	const activity =
		initial && /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(initial)
			? initial
			: null;
	const [activityLink, setActivityLink] = useState(activity);
	const [edit, setEdit] = useState<Assessment | null | undefined>(
		activity ? null : undefined,
	);
	const [family, setFamily] = useState("");
	const [scope, setScope] = useState("all");
	const [offset, setOffset] = useState(0);
	const [refresh, setRefresh] = useState(0);
	const [earlier, setEarlier] = useState<string | null>(null);
	const [selected, setSelected] = useState<Assessment[]>([]);
	const settings = useRequest(getAssessmentTemplates);
	const data = useRequest(
		useCallback(
			(signal) => {
				void refresh;
				const query = new URLSearchParams({ scope, offset: String(offset) });
				if (family) query.set("family", family);
				return getAssessments(query, signal);
			},
			[scope, offset, family, refresh],
		),
	);
	return (
		<div className="space-y-5">
			<header className="space-y-2">
				<a href="/training" className={styles.link}>
					← Training
				</a>
				<h1 className="text-3xl font-semibold tracking-tight">Assessments</h1>
				<p className={styles.muted}>
					Record field tests, lab observations and the evidence behind them.
				</p>
				{edit === undefined && (
					<button
						className={action}
						type="button"
						onClick={() => setEdit(null)}
					>
						Record assessment
					</button>
				)}
			</header>
			{settings.phase === "failed" && (
				<p role="status">Assessment templates unavailable.</p>
			)}
			{edit !== undefined && settings.phase === "ready" && (
				<AssessmentEditor
					key={edit?.assessment_id ?? "new"}
					current={edit}
					activity={activityLink}
					settings={settings.data}
					onCancel={() => {
						setEdit(undefined);
						setActivityLink(null);
					}}
					onSaved={() => {
						setEdit(undefined);
						setActivityLink(null);
						setOffset(0);
						setFamily("");
						setScope("all");
						setSelected([]);
						setRefresh((n) => n + 1);
					}}
				/>
			)}
			<div className={styles.fields}>
				<label className={styles.label}>
					Filter by assessment type
					<select
						className={field}
						value={family}
						onChange={(e) => {
							setFamily(e.target.value);
							setOffset(0);
						}}
					>
						<option value="">All types</option>
						{settings.phase === "ready" &&
							settings.data.templates.map((t) => (
								<option key={t.family} value={t.family}>
									{t.label}
								</option>
							))}
					</select>
				</label>
				<label className={styles.label}>
					Evidence links
					<select
						className={field}
						value={scope}
						onChange={(e) => {
							setScope(e.target.value);
							setOffset(0);
						}}
					>
						<option value="all">All assessments</option>
						<option value="linked">Linked only</option>
						<option value="standalone">Standalone only</option>
					</select>
				</label>
				{selected.length > 0 && (
					<button
						className={action}
						type="button"
						onClick={() => setSelected([])}
					>
						Clear comparison ({selected.length})
					</button>
				)}
			</div>
			{selected.length === 2 && (
				<Comparison first={selected[0]} second={selected[1]} />
			)}
			{data.phase === "loading" && <p role="status">Loading assessments…</p>}
			{data.phase === "failed" && (
				<p role="status">
					Assessments unavailable.{" "}
					<button
						className={styles.link}
						type="button"
						onClick={() => setRefresh((n) => n + 1)}
					>
						Retry
					</button>
				</p>
			)}
			{data.phase === "ready" && settings.phase === "ready" && (
				<>
					{data.data.items.length === 0 && (
						<p>No assessments recorded for this filter.</p>
					)}
					{data.data.items.map((record) => {
						const chosen = selected.some(
							(r) => r.assessment_id === record.assessment_id,
						);
						return (
							<article className={styles.panel} key={record.assessment_id}>
								<h2 className="font-semibold">
									{record.day} · {record.name}
								</h2>
								<p className={styles.muted}>
									{
										settings.data.templates.find(
											(t) => t.family === record.family,
										)?.label
									}{" "}
									·{" "}
									{record.recording || record.race
										? "Linked evidence"
										: "Standalone"}
								</p>
								<details>
									<summary>Measurements and stages</summary>
									<Evidence record={record} settings={settings.data} />
								</details>
								<div className={styles.fields}>
									<button
										className={action}
										type="button"
										onClick={() => {
											setActivityLink(null);
											setEdit(record);
											window.scrollTo(0, 0);
										}}
									>
										Edit assessment
									</button>
									<button
										className={action}
										type="button"
										aria-pressed={chosen}
										disabled={selected.length === 2 && !chosen}
										onClick={() =>
											setSelected((rows) =>
												chosen
													? rows.filter(
															(r) => r.assessment_id !== record.assessment_id,
														)
													: [...rows, record],
											)
										}
									>
										{chosen
											? "Remove from comparison"
											: "Select for comparison"}
									</button>
									{record.revision > 1 && (
										<button
											className={action}
											type="button"
											aria-expanded={earlier === record.assessment_id}
											onClick={() =>
												setEarlier(
													earlier === record.assessment_id
														? null
														: record.assessment_id,
												)
											}
										>
											Revision history
										</button>
									)}
								</div>
								{earlier === record.assessment_id && (
									<Revisions
										key={record.revision}
										record={record}
										settings={settings.data}
									/>
								)}
							</article>
						);
					})}
					<div className={styles.fields}>
						{offset > 0 && (
							<button
								className={action}
								type="button"
								onClick={() => setOffset(Math.max(0, offset - 20))}
							>
								Newer assessments
							</button>
						)}
						{data.data.next_offset !== null && (
							<button
								className={action}
								type="button"
								onClick={() => setOffset(data.data.next_offset ?? offset)}
							>
								Older assessments
							</button>
						)}
					</div>
				</>
			)}
		</div>
	);
}
