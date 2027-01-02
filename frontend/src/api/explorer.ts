type Schema<T> = (value: unknown) => value is T;
const finite: Schema<number> = (v): v is number =>
	typeof v === "number" && Number.isFinite(v);
const string: Schema<string> = (v): v is string => typeof v === "string";
const bool: Schema<boolean> = (v): v is boolean => typeof v === "boolean";
const integer: Schema<number> = (v): v is number =>
	finite(v) && Number.isInteger(v) && v >= 0;
const optional =
	<T>(test: Schema<T>): Schema<T | null> =>
	(v): v is T | null =>
		v === null || test(v);
// Smoothing fields are additive. A running backend may predate the frontend.
const additive =
	<T>(test: Schema<T>): Schema<T | null | undefined> =>
	(v): v is T | null | undefined =>
		v === undefined || v === null || test(v);
const array =
	<T>(test: Schema<T>): Schema<T[]> =>
	(v): v is T[] =>
		Array.isArray(v) && v.every(test);
type Shape = Record<string, Schema<unknown>>;
type Parsed<S extends Shape> = {
	[K in keyof S]: S[K] extends Schema<infer T> ? T : never;
};
const shape =
	<S extends Shape>(checks: S): Schema<Parsed<S>> =>
	(v): v is Parsed<S> =>
		typeof v === "object" &&
		v !== null &&
		Object.entries(checks).every(([key, test]) => test(Reflect.get(v, key)));

const row = shape({
	id: string,
	title: string,
	selection: integer,
	start_at_utc: string,
	local_date: optional(string),
	date_source: string,
	indoor: optional(bool),
	distance_m: optional(finite),
	timer_duration_s: optional(finite),
});
const summary = shape({
	distance_m: optional(finite),
	timer_duration_s: optional(finite),
	elapsed_duration_s: optional(finite),
	moving_duration_s: optional(finite),
	avg_hr_bpm: optional(finite),
	avg_speed_m_s: optional(finite),
	avg_cadence_steps_min: optional(finite),
	elevation_gain_m: optional(finite),
	workout_rpe_raw: additive(finite),
	field_notes: array(
		shape({ field: string, code: string, source_field: string }),
	),
});
const purpose = shape({
	suggested: optional(string),
	override: optional(string),
	effective: optional(string),
	reason: string,
	method: string,
});
const workoutAnalysis = shape({
	proposal: shape({
		purpose: optional(string),
		status: string,
		reason: string,
	}),
	structure: shape({
		shape: string,
		method: string,
		main_s: finite,
		coverage_s: finite,
		main_hr: optional(finite),
		pace_s_km: optional(finite),
		blocks: array(
			shape({
				start_s: finite,
				end_s: finite,
				role: string,
				lap: optional(integer),
			}),
		),
	}),
	rpe: optional(finite),
	race_day: optional(string),
	reference_pace_s_km: optional(finite),
	hr_zone_revision: optional(integer),
});
const detail = shape({
	treadmill: additive(bool),
	workout_analysis: additive(workoutAnalysis),
	classification_pending: additive(bool),
	source_title: additive(string),
	purpose: additive(purpose),
	purpose_options: additive(array(string)),

	recording: row,
	summary,
	laps: integer,
	samples: integer,
	timer_events: integer,
	pending: bool,
	decoder_version: string,
	mapping_version: string,
	connect_selected: bool,
	connect_distance_m: optional(finite),
	connect_rpe_raw: optional(finite),
	connect_description: additive(string),
});
const laps = shape({
	items: array(
		shape({
			seq: integer,
			distance_m: optional(finite),
			timer_s: optional(finite),
			elapsed_s: optional(finite),
			avg_hr_bpm: optional(finite),
			avg_cadence_steps_min: optional(finite),
		}),
	),
	next_offset: optional(integer),
});
const points = array(
	shape({
		seq: integer,
		elapsed_s: finite,
		value: finite,
		segment: integer,
	}),
);
const stream = shape({
	points,
	smoothed_points: additive(points),
	smoothing_window_s: additive(integer),
	start_s: finite,
	end_s: finite,
	available: integer,
	examined: integer,
	sampled: bool,
	more: bool,
	unit: string,
});
const page = shape({
	items: array(row),
	next_cursor: optional(string),
	undated: integer,
	purpose_options: additive(array(string)),
});

const metric = shape({
	value: optional(finite),
	known: integer,
	eligible: integer,
});
const periodCoverage = shape({
	checked: integer,
	provisional: integer,
	unchecked: integer,
	unresolved: integer,
	oldest_check: optional(string),
	newest_check: optional(string),
});
const period = shape({
	first: string,
	last: string,
	through: string,
	in_progress: bool,
	recordings: integer,
	running_days: integer,
	distance_m: metric,
	timer_s: metric,
	elapsed_s: metric,
	elevation_m: metric,
	coverage: periodCoverage,
});
const trainingSummary = shape({
	method: string,
	version: string,
	as_of: string,
	timezone: string,
	read_at: string,
	undated_recordings: integer,
	undated_issues: integer,
	unpublished_operations: integer,
	periods: array(period),
});
export type PeriodSummary = typeof period extends Schema<infer T> ? T : never;
export type PeriodMethod = "week" | "month";

const localRpe: Schema<number> = (v): v is number =>
	integer(v) && v >= 1 && v <= 10;
const annotation = shape({
	revision: integer,
	saved_at: optional(string),
	note: optional(string),
	purpose: optional(string),
	rpe: optional(localRpe),
});
const annotationHistory = shape({
	items: array(annotation),
	next_before: optional(integer),
});
const result = shape({
	result_id: string,
	revision: integer,
	saved_at: string,
	event_day: string,
	event_name: string,
	kind: string,
	distance_mm: integer,
	finish_ms: integer,
	timing: string,
	other_official_ms: optional(integer),
	activity_id: optional(string),
	reference: optional(string),
	conditions: optional(string),
	notes: optional(string),
	effort: additive(string),
	execution: additive(integer),
	tags: additive(array(string)),
	relevance: additive(string),
});
const resultConflict = shape({ detail: string, current: result });
const comparisonRow = shape({
	distance_m: finite,
	actual_s: optional(finite),
	reference_s: optional(finite),
	target_s: optional(finite),
	actual_pace: optional(finite),
	target_pace: optional(finite),
	deficit: optional(finite),
	actual_gap: optional(finite),
	target_gap: optional(finite),
	gap_difference: optional(finite),
});
const resultList = shape({ items: array(result), truncated: bool });
const resultHistory = shape({
	items: array(result),
	next_before: optional(integer),
});
const target = shape({ distance_mm: integer, finish_ms: integer });
const comparison = shape({
	version: string,
	exponent: finite,
	anchor: optional(result),
	actuals: array(result),
	target: optional(target),
	rows: array(comparisonRow),
});
export type PerformanceResult =
	typeof result extends Schema<infer T> ? T : never;
export type ResultFields = Omit<
	PerformanceResult,
	"result_id" | "revision" | "saved_at"
>;
export type ReferenceTarget = typeof target extends Schema<infer T> ? T : never;

const annotationConflict = shape({ detail: string, current: annotation });
export type Annotation = typeof annotation extends Schema<infer T> ? T : never;
export type AnnotationFields = Pick<Annotation, "note" | "purpose" | "rpe">;

export type Recording = typeof row extends Schema<infer T> ? T : never;
export type Detail = Awaited<ReturnType<typeof getDetail>>;
export type Stream = Awaited<ReturnType<typeof getStream>>;
export type Signal = "hr" | "pace";

export class ExplorerError extends Error {
	constructor(
		readonly status: number,
		readonly code: string,
	) {
		super(code);
	}
}

export class AnnotationConflict extends Error {
	constructor(readonly current: Annotation) {
		super("annotation_conflict");
	}
}

export class ResultConflict extends Error {
	constructor(readonly current: PerformanceResult) {
		super("result_conflict");
	}
}

async function read<T>(
	path: string,
	schema: Schema<T>,
	signal: AbortSignal,
	init?: RequestInit,
	root = "/activities",
	timeoutMs = 15000,
) {
	const response = await fetch(`/api/v1${root}${path}`, {
		...init,
		signal: AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)]),
		cache: "no-store",
		redirect: "error",
	});
	const body: unknown = await response.json();
	if (!response.ok) {
		if (
			response.status === 409 &&
			resultConflict(body) &&
			body.detail === "result_conflict"
		)
			throw new ResultConflict(body.current);
		if (
			response.status === 409 &&
			annotationConflict(body) &&
			body.detail === "annotation_conflict"
		) {
			throw new AnnotationConflict(body.current);
		}
		throw new ExplorerError(
			response.status,
			shape({ detail: string })(body) ? body.detail : "",
		);
	}
	if (!schema(body)) throw new ExplorerError(0, "invalid_contract");
	return body;
}
export const getPage = (search: string, signal: AbortSignal) =>
	read(`?${search}`, page, signal);
export const getDetail = (id: string, signal: AbortSignal) =>
	read(`/${encodeURIComponent(id)}`, detail, signal);
export const getLaps = (
	id: string,
	selection: number,
	offset: number,
	signal: AbortSignal,
) =>
	read(
		`/${encodeURIComponent(id)}/laps?selection=${selection}&offset=${offset}`,
		laps,
		signal,
	);
export const getStream = (
	id: string,
	selection: number,
	metric: Signal,
	start: number,
	signal: AbortSignal,
	historical = false,
) =>
	read(
		`/${encodeURIComponent(id)}/stream?selection=${selection}&signal=${metric}&start_s=${start}&smooth=true${historical ? "&historical=true" : ""}`,
		stream,
		signal,
	);

const annotationPath = (id: string) => `/${encodeURIComponent(id)}/annotation`;
export const getAnnotation = (id: string, signal: AbortSignal) =>
	read(annotationPath(id), annotation, signal);
export const saveAnnotation = (
	id: string,
	expected: number,
	fields: AnnotationFields,
	signal: AbortSignal,
) =>
	read(annotationPath(id), annotation, signal, {
		method: "PUT",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify({ ...fields, expected_revision: expected }),
	});
export const getAnnotationHistory = (
	id: string,
	before: number | null,
	signal: AbortSignal,
) =>
	read(
		`${annotationPath(id)}/history${before === null ? "" : `?before=${before}`}`,
		annotationHistory,
		signal,
	);

export const getTrainingSummary = (
	method: PeriodMethod,
	as_of: string,
	timezone: string,
	signal: AbortSignal,
) =>
	read(
		`?${new URLSearchParams({ method, as_of, timezone })}`,
		trainingSummary,
		signal,
		undefined,
		"/training/summary",
	);

export const getResults = (signal: AbortSignal) =>
	read("/results", resultList, signal, undefined, "/performance");
export const getResultHistory = (
	id: string,
	before: number | null,
	signal: AbortSignal,
) =>
	read(
		`/results/${encodeURIComponent(id)}/history${before === null ? "" : `?before=${before}`}`,
		resultHistory,
		signal,
		undefined,
		"/performance",
	);
function jsonRequest(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(body),
	};
}
export const saveResult = (
	id: string,
	expected: number,
	fields: ResultFields,
	signal: AbortSignal,
) =>
	read(
		`/results/${encodeURIComponent(id)}`,
		result,
		signal,
		jsonRequest("PUT", { ...fields, expected_revision: expected }),
		"/performance",
	);
export const compareResults = (
	anchor_id: string | null,
	actual_ids: string[],
	target: ReferenceTarget | null,
	signal: AbortSignal,
) =>
	read(
		"/comparison",
		comparison,
		signal,
		jsonRequest("POST", { anchor_id, actual_ids, target }),
		"/performance",
	);

function oneOf<const T extends readonly string[]>(
	...values: T
): Schema<T[number]> {
	return (value): value is T[number] =>
		typeof value === "string" && values.includes(value);
}

const band: Schema<[number, number]> = (v): v is [number, number] =>
	Array.isArray(v) && v.length === 2 && v.every(finite);
const domains: Schema<[number, number, number]> = (
	v,
): v is [number, number, number] =>
	Array.isArray(v) && v.length === 3 && v.every(finite);
const zone = shape({
	track: oneOf("pace", "hr", "marathon"),
	revision: integer,
	effective_day: string,
	approved_at: string,
	supersedes: optional(integer),
	source: oneOf("manual", "field", "lactate", "race"),
	evidence: optional(string),
	reason: string,
	lt1: optional(finite),
	lt2: optional(finite),
	near_lt1: optional(band),
	near_lt2: optional(band),
	marathon: optional(band),
});
const exposure = shape({
	seconds: optional(finite),
	eligible_seconds: finite,
	share: optional(finite),
});
const axis = shape({
	usable_seconds: finite,
	zero_speed_seconds: finite,
	missing_signal_seconds: finite,
	classified_seconds: finite,
	domains_seconds: optional(domains),
	domain_shares: optional(domains),
	near_lt1: exposure,
	near_lt2: exposure,
});
const intensityReport = shape({
	method: string,
	max_gap_s: integer,
	scope: optional(string),
	through: optional(string),
	timezone: string,
	zone_as_of: optional(string),
	sources: array(
		shape({
			activity_id: string,
			selection: integer,
			processing_id: string,
			local_date: optional(string),
			pace_revision: optional(integer),
			hr_revision: optional(integer),
			marathon_revision: optional(integer),
		}),
	),
	versions: array(zone),
	elapsed_seconds: optional(finite),
	elapsed_recordings: integer,
	active_seconds: optional(finite),
	timed_recordings: integer,
	unobserved_active_seconds: optional(finite),
	pace: axis,
	hr: axis,
	marathon: exposure,
	reasons: (v: unknown): v is Record<string, number> =>
		v !== null &&
		typeof v === "object" &&
		!Array.isArray(v) &&
		Object.values(v).every(integer),
	discovery: optional(periodCoverage),
	undated_recordings: integer,
});
export type ZoneVersion = typeof zone extends Schema<infer T> ? T : never;
export type ZoneProposal = Omit<ZoneVersion, "revision" | "approved_at"> & {
	expected_revision: number;
};
export type IntensityReport =
	typeof intensityReport extends Schema<infer T> ? T : never;

export const getZones = (signal: AbortSignal) =>
	read("/zones", array(zone), signal, undefined, "/training");
export const approveZone = (draft: ZoneProposal, signal: AbortSignal) =>
	read("/zones/approve", zone, signal, jsonRequest("POST", draft), "/training");

export function getIntensity(
	scope: { activity: string; selection: number } | { method: PeriodMethod },
	asOf: string,
	timezone: string,
	current: boolean,
	signal: AbortSignal,
) {
	const query = new URLSearchParams({
		as_of: asOf,
		timezone,
		current: String(current),
	});
	if ("activity" in scope) {
		query.set("selection", String(scope.selection));
		return read(
			`/${encodeURIComponent(scope.activity)}/intensity?${query}`,
			intensityReport,
			signal,
		);
	}
	query.set("method", scope.method);
	return read(
		`/intensity?${query}`,
		intensityReport,
		signal,
		undefined,
		"/training",
	);
}

const evidenceRecording = shape({
	id: string,
	selection: integer,
	processing_id: string,
	day: optional(string),
	title: string,
	indoor: optional(bool),
	distance_m: optional(finite),
	elapsed_s: optional(finite),
	timer_s: optional(finite),
	avg_hr_bpm: optional(finite),
});
const evidenceRace = shape({
	id: string,
	revision: integer,
	name: string,
	day: string,
	distance_m: finite,
	finish_s: finite,
	pace_s_km: finite,
	timing: string,
	linked: optional(evidenceRecording),
	candidates: array(evidenceRecording),
});
const zoneEvidence = shape({
	method: string,
	first: string,
	as_of: string,
	examined: integer,
	qualifying: integer,
	excluded: (v: unknown): v is Record<string, number> =>
		v !== null &&
		typeof v === "object" &&
		!Array.isArray(v) &&
		Object.values(v).every(integer),
	races: array(evidenceRace),
	observations: array(
		shape({
			recording: evidenceRecording,
			purpose: optional(string),
			window: shape({
				start_at: string,
				seconds: finite,
				pace_s_km: finite,
				hr_bpm: optional(finite),
				hr_covered_s: finite,
				altitude_span_m: optional(finite),
				half_speed_difference: finite,
			}),
		}),
	),
	boundaries: array(
		shape({
			threshold: oneOf("LT1", "LT2"),
			axis: oneOf("pace", "hr"),
			reason: oneOf(
				"no_verified_staged_assessment",
				"no_verified_sustained_effort_protocol",
			),
			range: (value: unknown): value is null => value === null,
		}),
	),
});
export type ZoneEvidence =
	typeof zoneEvidence extends Schema<infer T> ? T : never;

export const getZoneEvidence = (
	as_of: string,
	timezone: string,
	signal: AbortSignal,
) =>
	read(
		`/zones/suggestions?${new URLSearchParams({ as_of, timezone })}`,
		zoneEvidence,
		signal,
		undefined,
		"/training",
	);

export const confirmRaceRecording = (
	race: ZoneEvidence["races"][number],
	candidate: ZoneEvidence["races"][number]["candidates"][number],
	signal: AbortSignal,
) =>
	read(
		`/zones/suggestions/${encodeURIComponent(race.id)}/confirm-recording`,
		result,
		signal,
		jsonRequest("POST", {
			activity_id: candidate.id,
			selection: candidate.selection,
			expected_revision: race.revision,
		}),
		"/training",
	);

const datedStats = shape({
	observations: integer,
	latest: string,
	effective_count: finite,
	older_share: finite,
	mean: finite,
	quartiles: domains,
});
const previewEvidence = shape({
	activity_id: string,
	selection: integer,
	day: string,
	start_at: string,
	seconds: finite,
	pace_s_km: finite,
	hr_bpm: optional(finite),
	hr_covered_s: finite,
	indoor: optional(bool),
});
const referencePreview = shape({
	method: string,
	range: optional(band),
	centre: optional(finite),
	stats: optional(datedStats),
	examples: array(previewEvidence),
	note: string,
});
const sensitivity: Schema<
	[[number, number], [number, number], [number, number]]
> = (value): value is [[number, number], [number, number], [number, number]] =>
	Array.isArray(value) && value.length === 3 && value.every(band);
const previewAxis = shape({
	status: oneOf("provisional", "partial", "approved"),
	approved: optional(zone),
	lt1: optional(referencePreview),
	lt2: optional(referencePreview),
	observed_seconds: finite,
	distribution: optional(shape({ seconds: domains, sensitivity })),
});
const provisionalPreview = shape({
	method: string,
	half_life_days: integer,
	calculated_at: additive(string),
	cached: additive(bool),
	history_first: optional(string),
	as_of: string,
	period_first: string,
	examined: integer,
	steady_recordings: integer,
	undated: integer,
	excluded: (v: unknown): v is Record<string, number> =>
		v !== null &&
		typeof v === "object" &&
		!Array.isArray(v) &&
		Object.values(v).every(integer),
	active_seconds: finite,
	pace: previewAxis,
	hr: previewAxis,
	races: array(
		shape({
			id: string,
			revision: integer,
			name: string,
			day: string,
			distance_m: finite,
			finish_s: finite,
			pace_s_km: finite,
		}),
	),
});
export type ProvisionalPreview =
	typeof provisionalPreview extends Schema<infer T> ? T : never;

export const getProvisionalPreview = (
	method: PeriodMethod,
	as_of: string,
	timezone: string,
	signal: AbortSignal,
) =>
	read(
		`/zones/preview?${new URLSearchParams({ method, as_of, timezone })}`,
		provisionalPreview,
		signal,
		undefined,
		"/training",
		60000,
	);

const calendarAxis = shape({
	observed_seconds: finite,
	distribution: optional(shape({ seconds: domains, sensitivity })),
});
const reanalysisPeriod = shape({
	first: string,
	last: string,
	through: string,
	active_seconds: finite,
	pace: calendarAxis,
	hr: calendarAxis,
});
const zoneReanalysis = shape({
	method: string,
	reference: provisionalPreview,
	cached: bool,
	weeks: array(reanalysisPeriod),
	months: array(reanalysisPeriod),
});
export type ZoneReanalysis =
	typeof zoneReanalysis extends Schema<infer T> ? T : never;
export type ReanalysisPeriod =
	typeof reanalysisPeriod extends Schema<infer T> ? T : never;

export const getZoneReanalysis = (
	as_of: string,
	timezone: string,
	signal: AbortSignal,
) =>
	read(
		`/zones/reanalysis?${new URLSearchParams({ as_of, timezone })}`,
		zoneReanalysis,
		signal,
		undefined,
		"/training",
		60000,
	);

const roles = [
	"warmup",
	"main",
	"work",
	"recovery",
	"cooldown",
	"other",
] as const;
export type SessionRole = (typeof roles)[number];
const sessionRole: Schema<SessionRole> = (value): value is SessionRole =>
	roles.some((role) => value === role);
const segment = shape({
	start_s: finite,
	end_s: finite,
	role: sessionRole,
	selection: integer,
	processing_id: string,
	lap: optional(integer),
});
const member = shape({
	activity_id: string,
	role: sessionRole,
	segments: array(segment),
});
const effort = shape({
	effective: optional(finite),
	source: optional(string),
	local: optional(finite),
	fit_raw: optional(finite),
	connect_raw: optional(finite),
});
const sessionSource = shape({
	recording: row,
	processing_id: string,
	elapsed_s: optional(finite),
	effort: optional(effort),
});
const sessionRoles: Schema<Record<string, SessionRole>> = (
	value,
): value is Record<string, SessionRole> =>
	typeof value === "object" &&
	value !== null &&
	!Array.isArray(value) &&
	Object.values(value).every(sessionRole);
const sessionIndex = shape({
	id: string,
	revision: integer,
	recordings: array(row),
	gaps_s: optional(array(finite)),
	roles: additive(sessionRoles),
	whole_distance_m: additive(finite),
	whole_timer_s: additive(finite),
});
const sessionMetrics = shape({
	pieces: integer,
	timer_s: optional(finite),
	timer_complete: bool,
	distance_m: optional(finite),
	distance_complete: bool,
	pace_s_km: optional(finite),
	pace_complete: bool,
	paired_s: finite,
	hr_bpm: optional(finite),
	hr_s: finite,
});
const sessionDetail = shape({
	session: sessionIndex,
	members: array(member),
	sources: array(sessionSource),
	segments: array(shape({ activity_id: string, segment, stale: bool })),
	chronological: bool,
	whole: sessionMetrics,
	main: sessionMetrics,
	recovery: sessionMetrics,
	rpe_activity_id: optional(string),
	rpe: optional(effort),
});
const sessionContext = shape({
	anchor_id: string,
	revision: integer,
	session: optional(sessionDetail),
	nearby: array(sessionSource),
});
const lapSlice = shape({
	seq: integer,
	start_s: finite,
	end_s: finite,
	timer_s: optional(finite),
	distance_m: optional(finite),
	label: optional(string),
	step: optional(integer),
	boundary_source: string,
});
const sessionEditor = shape({
	laps: array(lapSlice),
	start_s: optional(finite),
	end_s: optional(finite),
});
const sessionHistory = shape({
	items: array(
		shape({
			revision: integer,
			members: array(member),
			saved_at: optional(string),
		}),
	),
	next_before: optional(integer),
});

export type SessionIndex =
	typeof sessionIndex extends Schema<infer T> ? T : never;
export type SessionContext =
	typeof sessionContext extends Schema<infer T> ? T : never;
export type SessionDetail =
	typeof sessionDetail extends Schema<infer T> ? T : never;
export type SessionMember = typeof member extends Schema<infer T> ? T : never;
export type SessionSegment = typeof segment extends Schema<infer T> ? T : never;
export type SessionSource =
	typeof sessionSource extends Schema<infer T> ? T : never;
export type SessionEffort = typeof effort extends Schema<infer T> ? T : never;

const sessionPath = (id: string) => `/${encodeURIComponent(id)}`;
export const getSessions = (signal: AbortSignal) =>
	read("", array(sessionIndex), signal, undefined, "/sessions");
export const getSessionContext = (
	id: string,
	activity: boolean,
	signal: AbortSignal,
) =>
	activity
		? read(`${sessionPath(id)}/session`, sessionContext, signal)
		: read(sessionPath(id), sessionContext, signal, undefined, "/sessions");
export const saveSession = (
	id: string,
	revision: number,
	members: SessionMember[],
	signal: AbortSignal,
) =>
	read(
		sessionPath(id),
		sessionContext,
		signal,
		{
			method: "PUT",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ expected_revision: revision, members }),
		},
		"/sessions",
	);
export const getSessionHistory = (
	id: string,
	before: number | null,
	signal: AbortSignal,
) =>
	read(
		`${sessionPath(id)}/history${before === null ? "" : `?before=${before}`}`,
		sessionHistory,
		signal,
		undefined,
		"/sessions",
	);
export const getSessionEditor = (
	id: string,
	selection: number,
	signal: AbortSignal,
	cuts?: { start_s: number; end_s: number },
) => {
	const query = new URLSearchParams({ selection: String(selection) });
	if (cuts) {
		query.set("start_s", String(cuts.start_s));
		query.set("end_s", String(cuts.end_s));
	}
	return read(
		`${sessionPath(id)}/session-editor?${query}`,
		sessionEditor,
		signal,
	);
};

const loadTotal = shape({
	value: optional(finite),
	scored: integer,
	eligible: integer,
	covered_s: finite,
	timer_s: finite,
	complete: bool,
});
const loadProfile = shape({
	garmin_reference: bool,
	revision: integer,
	effective_day: string,
	resting_bpm: integer,
	maximum_bpm: integer,
	coefficients: string,
	resting_source: string,
	maximum_source: string,
	saved_at: string,
});
const loadContribution = shape({
	activity_id: string,
	day: optional(string),
	selection: integer,
	processing_id: string,
	rating_activity_id: optional(string),
	rpe: shape({
		value: optional(finite),
		timer_s: optional(finite),
		rating: optional(finite),
		source: optional(string),
		basis: string,
		reason: optional(string),
	}),
	trimp: shape({
		value: optional(finite),
		active_s: optional(finite),
		observed_s: finite,
		mean_bpm: optional(finite),
		out_of_range_s: finite,
		profile_revision: optional(integer),
		reason: optional(string),
	}),
});
const trainingLoad = shape({
	rpe_method: string,
	trimp_method: string,
	coverage_gate: finite,
	rpe: loadTotal,
	trimp: loadTotal,
	external: shape({ distance: metric, timer: metric, ascent: metric }),
	recordings: array(loadContribution),
	profiles: array(loadProfile),
	days: array(shape({ day: string, rpe: loadTotal, trimp: loadTotal })),
	purposes: additive(
		array(shape({ purpose: string, rpe: loadTotal, trimp: loadTotal })),
	),
	first: optional(string),
	through: optional(string),
	chronological: bool,
});
const peaks = array(
	shape({
		window_s: integer,
		examples: array(
			shape({
				activity_id: string,
				selection: integer,
				day: string,
				end_at: string,
				mean_bpm: finite,
			}),
		),
	}),
);
export type TrainingLoad =
	typeof trainingLoad extends Schema<infer T> ? T : never;
export type LoadProfile =
	typeof loadProfile extends Schema<infer T> ? T : never;
export type LoadProfileFields = Omit<
	LoadProfile,
	"revision" | "saved_at" | "garmin_reference"
>;

export const getTrainingLoad = (
	method: PeriodMethod,
	asOf: string,
	timezone: string,
	signal: AbortSignal,
) =>
	read(
		`/load?${new URLSearchParams({ method, as_of: asOf, timezone })}`,
		trainingLoad,
		signal,
		undefined,
		"/training",
	);
export const getActivityLoad = (
	id: string,
	scope: "session" | "recording",
	signal: AbortSignal,
) =>
	read(`/${encodeURIComponent(id)}/load?scope=${scope}`, trainingLoad, signal);
export const getLoadProfiles = (signal: AbortSignal) =>
	read("/load/profiles", array(loadProfile), signal, undefined, "/training");
export const saveLoadProfile = (
	fields: LoadProfileFields,
	revision: number,
	signal: AbortSignal,
) =>
	read(
		"/load/profiles",
		loadProfile,
		signal,
		{
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ ...fields, expected_revision: revision }),
		},
		"/training",
	);
export const getLoadPeaks = (asOf: string, signal: AbortSignal) =>
	read(
		`/load/peak-evidence?${new URLSearchParams({ as_of: asOf })}`,
		peaks,
		signal,
		undefined,
		"/training",
		60000,
	);

const trendPoint = shape({
	first: string,
	last: string,
	through: string,
	value: optional(finite),
	known_days: integer,
	complete_days: integer,
	days: integer,
	partial: bool,
	covered_s: optional(finite),
	timer_s: optional(finite),
	profiles: array(integer),
});
const trendsReport = shape({
	version: string,
	input_method: string,
	as_of: string,
	timezone: string,
	points: array(trendPoint),
	comparison: optional(
		shape({
			recent: trendPoint,
			baseline: trendPoint,
			recent_mean: optional(finite),
			baseline_mean: optional(finite),
			ratio: optional(finite),
		}),
	),
	weeks: array(
		shape({
			point: trendPoint,
			monotony: optional(finite),
			strain: optional(finite),
		}),
	),
});
export type TrendPoint = typeof trendPoint extends Schema<infer T> ? T : never;
export type TrendMetric = "distance" | "timer" | "rpe" | "trimp";
export const getTrainingTrends = (
	options: {
		method: PeriodMethod;
		mode: "calendar" | "rolling";
		metric: TrendMetric;
		width: string;
		as_of: string;
		timezone: string;
	},
	signal: AbortSignal,
) =>
	read(
		`/trends?${new URLSearchParams(options)}`,
		trendsReport,
		signal,
		undefined,
		"/training",
		60000,
	);

const insightReview = shape({
	choice: string,
	note: optional(string),
	revision: integer,
});
const prescription = shape({
	shape: string,
	environment: string,
	pace_basis: string,
	work: array(finite),
	work_unit: string,
	recovery: array(finite),
	recovery_type: string,
});
const comparedWorkout = shape({
	id: string,
	day: optional(string),
	title: string,
	prescription,
	execution: shape({
		work_s: optional(finite),
		work_m: optional(finite),
		pace_s_km: optional(finite),
		hr: optional(finite),
		hr_s: finite,
		rpe: optional(finite),
		rep_spread_s_km: optional(finite),
		corrected: additive(bool),
	}),
});
const workoutMatch = shape({
	workout: comparedWorkout,
	differences: array(string),
	review_key: string,
	review: optional(insightReview),
	pace_delta: optional(finite),
	matched_reps: optional(integer),
});
const insightShift = optional(
	shape({
		earlier: finite,
		later: finite,
		minimum: finite,
		maximum: finite,
		count: integer,
	}),
);
const workoutInsights = shape({
	version: string,
	anchor: optional(comparedWorkout),
	close: array(workoutMatch),
	qualified: array(workoutMatch),
	excluded: array(workoutMatch),
	pace_trend: insightShift,
	work_trend: insightShift,
	rpe_trend: insightShift,
});
const exposureWindow = optional(
	shape({
		revision: integer,
		above_lt2_s: optional(finite),
		covered_s: finite,
		active_s: optional(finite),
	}),
);
const consistencyWindow = shape({
	first: string,
	last: string,
	distance_m: finite,
	timer_s: finite,
	running_days: integer,
	hard_sessions: integer,
	pace: exposureWindow,
	hr: exposureWindow,
});
const trainingFlag = shape({
	kind: string,
	first: string,
	last: string,
	review_key: string,
	review: optional(insightReview),
	distance_m: optional(finite),
	typical_m: optional(finite),
});
const consistencyReport = shape({
	version: string,
	workout: optional(
		shape({
			anchor: comparedWorkout,
			prior: workoutMatch,
			pace_trend: insightShift,
		}),
	),
	weeks: array(
		shape({
			first: string,
			through: string,
			days: integer,
			checked_days: integer,
			running_days: integer,
			rest_days: integer,
			unknown_days: integer,
			distance_m: optional(finite),
			timer_s: optional(finite),
			complete: bool,
		}),
	),
	comparison: optional(
		shape({ recent: consistencyWindow, baseline: consistencyWindow }),
	),
	hard_sessions: array(
		shape({
			id: string,
			day: string,
			title: string,
			evidence: string,
			candidate: bool,
			gap_hours: optional(finite),
			previous: optional(string),
		}),
	),
	flags: array(trainingFlag),
});

export type ComparedWorkout =
	typeof comparedWorkout extends Schema<infer T> ? T : never;
export type WorkoutMatch =
	typeof workoutMatch extends Schema<infer T> ? T : never;
export type TrainingFlag =
	typeof trainingFlag extends Schema<infer T> ? T : never;
export const getSimilarWorkouts = (
	id: string,
	weeks: string,
	signal: AbortSignal,
) =>
	read(
		`/${encodeURIComponent(id)}/similar-workouts?weeks=${weeks}`,
		workoutInsights,
		signal,
		undefined,
		"/activities",
		60000,
	);
export const getTrainingConsistency = (
	asOf: string,
	timezone: string,
	signal: AbortSignal,
) =>
	read(
		`/consistency?${new URLSearchParams({ as_of: asOf, timezone })}`,
		consistencyReport,
		signal,
		undefined,
		"/training",
		60000,
	);
export const saveInsightReview = (
	key: string,
	choice: string,
	note: string | null,
) =>
	read(
		`/insight-review/${encodeURIComponent(key)}`,
		insightReview,
		new AbortController().signal,
		{
			method: "PUT",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ choice, note }),
		},
		"/training",
	);

const longRunItem = shape({
	id: string,
	day: string,
	title: string,
	purpose: optional(string),
	environment: string,
	race: bool,
	main_distance_m: optional(finite),
	main_timer_s: optional(finite),
	whole_distance_m: optional(finite),
	whole_timer_s: optional(finite),
	reasons: array(string),
	review: optional(insightReview),
	tags: array(string),
	pace_covered_s: finite,
	hr_covered_s: finite,
	rpe_load: optional(finite),
	rpe_complete: bool,
	trimp: optional(finite),
	trimp_complete: bool,
	quality_s: optional(finite),
	quality_m: optional(finite),
	marathon_s: optional(finite),
	late_marathon_s: optional(finite),
});
const driftWindow = optional(
	shape({
		first: finite,
		end: finite,
		paired_s: finite,
		pace_s_km: optional(finite),
		hr: optional(finite),
		moving_pace_s_km: optional(finite),
	}),
);
const longRunDetail = shape({
	item: longRunItem,
	blocks: array(
		shape({
			recording_id: string,
			first: finite,
			end: finite,
			kind: string,
			pace_s_km: optional(finite),
		}),
	),
	drift: shape({
		early: driftWindow,
		late: driftWindow,
		percent: optional(finite),
		pace_fade_s_km: optional(finite),
		pace_change_at_similar_hr: optional(finite),
		hr_change_at_similar_pace: optional(finite),
		reason: optional(string),
		qualification: optional(string),
	}),
	drift_recording: optional(string),
	late: driftWindow,
	late_recording: optional(string),
	pace_revision: optional(integer),
	hr_revision: optional(integer),
	marathon_revision: optional(integer),
	marathon_band: optional(array(finite)),
});
const longRunMatch = shape({
	workout: longRunItem,
	differences: array(string),
	drift_pct: optional(finite),
});
const longRunLoadWindow = shape({
	distance: trendPoint,
	rpe: trendPoint,
	trimp: trendPoint,
});
const longRunReport = shape({
	version: string,
	run: longRunDetail,
	close: array(longRunMatch),
	qualified: array(longRunMatch),
	preceding_7: longRunLoadWindow,
	preceding_28: longRunLoadWindow,
	week: longRunLoadWindow,
	session_rpe_load: optional(finite),
	session_rpe_complete: bool,
	session_trimp: optional(finite),
	session_trimp_complete: bool,
	week_distance_share: optional(finite),
});
const longRunPage = shape({
	version: string,
	as_of: string,
	items: array(longRunItem),
	tags: array(string),
	total: integer,
});
export type LongRunItem =
	typeof longRunItem extends Schema<infer T> ? T : never;
export type LongRunReport = Awaited<ReturnType<typeof getLongRun>>;
export const getLongRuns = (
	filters: {
		as_of: string;
		timezone: string;
		include_races: string;
		tag: string;
		offset: string;
	},
	signal: AbortSignal,
) =>
	read(
		`/long-runs?${new URLSearchParams(filters)}`,
		longRunPage,
		signal,
		undefined,
		"/training",
		60000,
	);
export const getLongRun = (id: string, timezone: string, signal: AbortSignal) =>
	read(
		`/${encodeURIComponent(id)}/long-run?${new URLSearchParams({ timezone })}`,
		longRunReport,
		signal,
		undefined,
		"/activities",
		60000,
	);
export const saveLongRun = (
	id: string,
	include: boolean | null,
	note: string | null,
	revision: number,
) =>
	read(
		`/${encodeURIComponent(id)}/long-run`,
		insightReview,
		new AbortController().signal,
		{
			method: "PUT",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ include, note, expected_revision: revision }),
		},
	);

const rung = shape({
	distance_m: finite,
	best: optional(result),
	selected: optional(result),
	best_gap: optional(finite),
	selected_gap: optional(finite),
	equivalents: array(finite),
	difference_pct: array(optional(finite)),
	history: array(
		shape({ result, personal_best: bool, recent: bool, representative: bool }),
	),
});
const ladder = shape({
	version: string,
	reference_version: string,
	exponent: finite,
	first: string,
	through: string,
	anchors: array(result),
	rows: array(rung),
	unknown_timing: integer,
});
const candidate = shape({
	activity_id: string,
	day: optional(string),
	name: string,
	kind: string,
	distance_m: optional(finite),
	elapsed_s: optional(finite),
	dismissed: bool,
	matches: array(result),
});
export type RaceCandidate =
	typeof candidate extends Schema<infer T> ? T : never;
export type RaceRung = typeof rung extends Schema<infer T> ? T : never;
export function getLadder(
	day: string,
	months: number,
	trials: boolean,
	known: boolean,
	signal: AbortSignal,
) {
	const params = new URLSearchParams({
		through: day,
		months: String(months),
		trials: String(trials),
	});
	if (known) params.set("known_at", `${day}T23:59:59.999999Z`);
	return read(`/ladder?${params}`, ladder, signal, undefined, "/performance");
}
export const discoverRaces = (signal: AbortSignal) =>
	read("/discovery", array(candidate), signal, undefined, "/performance");
export const dismissRace = (id: string, dismissed: boolean) =>
	read(
		`/discovery/${encodeURIComponent(id)}?dismissed=${dismissed}`,
		bool,
		new AbortController().signal,
		{ method: "PUT" },
		"/performance",
	);

const paceMap: Schema<Record<string, number>> = (
	v,
): v is Record<string, number> =>
	typeof v === "object" &&
	v !== null &&
	!Array.isArray(v) &&
	Object.values(v).every(finite);
const indoorView = shape({
	selection: integer,
	processing: string,
	revision: integer,
	stale: bool,
	marked: bool,
	calibrated_m: optional(finite),
	lap_total_m: optional(finite),
	paces: paceMap,
	reps: array(shape({ seq: integer, seconds: finite, metres: finite })),
});
export type IndoorView = typeof indoorView extends Schema<infer T> ? T : never;
export const indoorPace = (id: string, signal: AbortSignal) =>
	read(`/${id}/indoor-pace`, indoorView, signal);
export const savePace = (
	id: string,
	{ selection, processing, revision }: IndoorView,
	paces: Record<string, number>,
) =>
	read(`/${id}/indoor-pace`, indoorView, new AbortController().signal, {
		method: "PUT",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify({ selection, processing, revision, paces }),
	});
const shapeEffort = shape({
	id: string,
	day: string,
	environment: string,
	seconds: array(finite),
	recovery: array(finite),
	pace: finite,
	hr: optional(finite),
	rpe: finite,
	corrected: bool,
});
export type ShapeEffort =
	typeof shapeEffort extends Schema<infer T> ? T : never;
const currentShape = shape({
	exponent: finite,
	version: string,
	through: string,
	rows: array(
		shape({
			distance_m: finite,
			best: optional(result),
			history: array(
				shape({
					day: string,
					reference_s: optional(finite),
					race_s: optional(finite),
					sets: integer,
				}),
			),
			recent_sets: integer,
			anchor_age_days: optional(integer),
			four_week_delta_s: optional(finite),
			matches: array(shapeEffort),
			goal: shape({
				target_s: optional(finite),
				target_pace: optional(finite),
				deficit: optional(finite),
				reference_gap: optional(finite),
				target_gap: optional(finite),
				gap_difference: optional(finite),
			}),
			anchor: optional(result),
			reference_s: optional(finite),
			latest: optional(shapeEffort),
			rep_band_s: optional(array(finite)),
			previous: optional(shapeEffort),
			change: optional(finite),
		}),
	),
});
export type ShapeRow = Awaited<ReturnType<typeof getShape>>["rows"][number];
export const getShape = (
	through: string,
	trials: boolean,
	signal: AbortSignal,
	goal?: ReferenceTarget,
) =>
	read(
		`/shape?${new URLSearchParams({ through, trials: String(trials), ...(goal ? { goal_m: String(goal.distance_mm / 1000), goal_ms: String(goal.finish_ms) } : {}) })}`,
		currentShape,
		signal,
		undefined,
		"/performance",
	);

const running = shape({
	corrected_s: finite,
	version: string,
	issue: optional(string),
	active_s: optional(finite),
	pause_s: optional(finite),
	running_s: optional(finite),
	walking_s: optional(finite),
	stationary_s: optional(finite),
	uncertain_s: optional(finite),
	running_m: optional(finite),
	pace_s_km: optional(finite),
	splits: array(
		shape({
			number: integer,
			distance_m: finite,
			time_s: finite,
			pace_s_km: finite,
		}),
	),
});
export const getRunning = (
	id: string,
	selection: number,
	signal: AbortSignal,
) =>
	read(
		`/${encodeURIComponent(id)}/running?selection=${selection}`,
		running,
		signal,
	);

const paceCoverage = shape({
	faster: finite,
	faster_m: finite,
	in_range_m: finite,
	slower_m: finite,
	in_range: finite,
	slower: finite,
	observed_s: finite,
	hr_s: finite,
	paired_hr_s: finite,
	eligible_s: finite,
});
const preparationDistance = shape({
	distance_m: finite,
	work: paceCoverage,
	background: paceCoverage,
	previous_work: optional(paceCoverage),
	weeks: array(
		shape({
			first: string,
			work: paceCoverage,
			long_run_s: finite,
			sessions: integer,
		}),
	),
	sessions: array(
		shape({
			id: string,
			day: string,
			title: string,
			purpose: optional(string),
			environment: string,
			timer_s: optional(finite),
			distance_m: optional(finite),
			rpe: optional(finite),
			long_run: bool,
			band: optional(
				shape({
					low: finite,
					high: finite,
					pace: optional(finite),
					source: string,
					result: optional(result),
					revision: optional(integer),
					effective_day: optional(string),
				}),
			),
			work: paceCoverage,
			background: paceCoverage,
			longest_s: finite,
			late_s: optional(finite),
			substantial: bool,
			late_pace_change: optional(finite),
			late_hr_change: optional(finite),
			lt1: optional(finite),
			lt2: optional(finite),
			threshold_revision: optional(integer),
			blocks: array(
				shape({
					recording_id: string,
					first: finite,
					end: finite,
					role: string,
					source: string,
					pace: optional(finite),
					hr: optional(finite),
					category: optional(string),
					coverage: paceCoverage,
				}),
			),
		}),
	),
});
const preparationReport = shape({
	version: string,
	first: string,
	through: string,
	distance: preparationDistance,
	rows: array(preparationDistance),
	races: array(result),
	conversion: optional(
		shape({
			race: result,
			anchor: optional(result),
			equivalent_s: optional(finite),
			difference_s: optional(finite),
			difference_pct: optional(finite),
			reference_age_days: optional(integer),
			alternatives: array(
				(v): v is [PerformanceResult, string] =>
					Array.isArray(v) && v.length === 2 && result(v[0]) && string(v[1]),
			),
		}),
	),
});
export type PreparationReport = Awaited<ReturnType<typeof getPreparation>>;
export const getPreparation = (
	through: string,
	distance: number,
	race: string,
	goal: ReferenceTarget | null,
	equivalents: boolean,
	signal: AbortSignal,
) =>
	read(
		`/preparation?${new URLSearchParams({
			through,
			distance: String(distance),
			equivalents: String(equivalents),
			...(race ? { race_id: race } : {}),
			...(goal
				? {
						goal_m: String(goal.distance_mm / 1000),
						goal_ms: String(goal.finish_ms),
					}
				: {}),
		})}`,
		preparationReport,
		signal,
		undefined,
		"/performance",
	);

const baseline = shape({
	kind: oneOf("exact_distance", "fixed_reference"),
	source: result,
	source_age_days: integer,
	time_s: finite,
	pace_s_km: finite,
	goal_gap_s: optional(finite),
	goal_gap_s_km: optional(finite),
});
const baselineSnapshot = shape({
	snapshot_id: string,
	saved_at: string,
	saved_day: string,
	timezone: string,
	event_day: string,
	distance_mm: integer,
	goal_ms: optional(integer),
	method: string,
	baselines: array(baseline),
	comparisons: array(
		shape({
			revision: integer,
			compared_at: string,
			result,
			errors: array(
				shape({
					kind: oneOf("exact_distance", "fixed_reference"),
					signed_s: finite,
					absolute_s: finite,
					signed_s_km: finite,
				}),
			),
		}),
	),
});
const baselinePage = shape({
	items: array(baselineSnapshot),
	next_offset: optional(integer),
});
export type BaselineSnapshot =
	typeof baselineSnapshot extends Schema<infer Value> ? Value : never;

export type BaselinePlan = Pick<
	BaselineSnapshot,
	"event_day" | "distance_mm" | "goal_ms" | "timezone"
>;
export const getBaselines = (offset: number, signal: AbortSignal) =>
	read(
		`/baselines?offset=${offset}`,
		baselinePage,
		signal,
		undefined,
		"/performance",
	);
export const saveBaseline = (
	id: string,
	plan: BaselinePlan,
	signal: AbortSignal,
) =>
	read(
		`/baselines/${encodeURIComponent(id)}`,
		baselineSnapshot,
		signal,
		jsonRequest("PUT", plan),
		"/performance",
	);
export const scoreBaseline = (
	snapshot: BaselineSnapshot,
	outcome: PerformanceResult,
	signal: AbortSignal,
) =>
	read(
		`/baselines/${encodeURIComponent(snapshot.snapshot_id)}/outcome`,
		baselineSnapshot,
		signal,
		jsonRequest("PUT", {
			result_id: outcome.result_id,
			result_revision: outcome.revision,
			expected_revision: snapshot.comparisons[0]?.revision ?? 0,
		}),
		"/performance",
	);

const assessmentLink = shape({ id: string, revision: integer });
const assessmentBounds = shape({ start_s: finite, end_s: finite });
const assessmentObservation = shape({
	metric: string,
	value: finite,
	unit: string,
	source: string,
	observed_on: optional(string),
	sample_offset_s: optional(finite),
	notes: optional(string),
});
const assessmentStage = shape({
	label: string,
	bounds: optional(assessmentBounds),
	observations: array(assessmentObservation),
});
const assessmentFields = {
	name: string,
	day: string,
	family: string,
	protocol: optional(string),
	protocol_version: optional(string),
	conditions: optional(string),
	notes: optional(string),
	recording: optional(assessmentLink),
	race: optional(assessmentLink),
	bounds: optional(assessmentBounds),
	observations: array(assessmentObservation),
	stages: array(assessmentStage),
};
const assessment = shape({
	...assessmentFields,
	assessment_id: string,
	revision: integer,
	saved_at: string,
	template_version: string,
	recording_evidence: optional(
		shape({
			title: string,
			date: optional(string),
			processing: string,
			observations: array(assessmentObservation),
			stages: array(array(assessmentObservation)),
		}),
	),
	race_evidence: optional(result),
});
const assessmentTemplates = shape({
	version: string,
	templates: array(
		shape({ family: string, label: string, suggested: array(string) }),
	),
	metrics: array(shape({ key: string, label: string, units: array(string) })),
});
const comparisonValue = shape({
	value: finite,
	unit: string,
	source: string,
	original_value: finite,
	original_unit: string,
	observed_on: optional(string),
	sample_offset_s: optional(finite),
	notes: optional(string),
});
const assessmentComparison = shape({
	qualifications: array(string),
	rows: array(
		shape({
			label: string,
			first: array(comparisonValue),
			second: array(comparisonValue),
		}),
	),
});
export type Assessment = Awaited<ReturnType<typeof saveAssessment>>;
export type AssessmentTemplates = Awaited<
	ReturnType<typeof getAssessmentTemplates>
>;
export type AssessmentFields = Parsed<typeof assessmentFields>;
export type AssessmentObservation = AssessmentFields["observations"][number];
export type AssessmentLink = NonNullable<AssessmentFields["recording"]>;
export const getAssessmentTemplates = (signal: AbortSignal) =>
	read("/templates", assessmentTemplates, signal, undefined, "/assessments");
export const getAssessments = (query: URLSearchParams, signal: AbortSignal) =>
	read(
		`?${query}`,
		shape({ items: array(assessment), next_offset: optional(integer) }),
		signal,
		undefined,
		"/assessments",
	);
export const getAssessmentHistory = (
	id: string,
	before: number | null,
	signal: AbortSignal,
) =>
	read(
		`/${encodeURIComponent(id)}/history${before === null ? "" : `?before=${before}`}`,
		shape({ items: array(assessment), next_before: optional(integer) }),
		signal,
		undefined,
		"/assessments",
	);
export const saveAssessment = (
	id: string,
	expected_revision: number,
	fields: AssessmentFields,
	signal: AbortSignal,
) =>
	read(
		`/${encodeURIComponent(id)}`,
		assessment,
		signal,
		jsonRequest("PUT", { ...fields, expected_revision }),
		"/assessments",
	);
export const compareAssessments = (
	first: AssessmentLink,
	second: AssessmentLink,
	signal: AbortSignal,
) =>
	read(
		"/comparison",
		assessmentComparison,
		signal,
		jsonRequest("POST", { first, second }),
		"/assessments",
	);

const aerobicPoint = shape({
	id: string,
	session_id: string,
	day: string,
	title: string,
	environment: string,
	terrain: string,
	selection: integer,
	window: driftWindow,
	override_revision: optional(integer),
});
const aerobicRun = shape({
	id: string,
	recording_id: optional(string),
	day: string,
	title: string,
	main_s: optional(finite),
	late_elapsed_s: optional(finite),
	preceding_distance_m: optional(finite),
	environment: string,
	tags: array(string),
	terrain: string,
	drift: shape({
		early: driftWindow,
		late: driftWindow,
		percent: optional(finite),
		pace_fade_s_km: optional(finite),
		pace_change_at_similar_hr: optional(finite),
		hr_change_at_similar_pace: optional(finite),
		reason: optional(string),
		qualification: optional(string),
	}),
});
const numericPair: Schema<[number, number]> = (
	value,
): value is [number, number] =>
	Array.isArray(value) && value.length === 2 && value.every(finite);
const recordOf =
	<T>(item: Schema<T>): Schema<Record<string, T>> =>
	(value): value is Record<string, T> =>
		typeof value === "object" &&
		value !== null &&
		!Array.isArray(value) &&
		Object.values(value).every(item);
const aerobicSeries = shape({
	band: optional(numericPair),
	baseline: optional(finite),
	baseline_count: integer,
	samples: array(
		shape({
			id: string,
			day: string,
			title: string,
			value: finite,
			context: finite,
			change: optional(finite),
			distance_m: additive(finite),
			avg_hr_bpm: additive(finite),
		}),
	),
	rolling: array(
		shape({ day: string, change: optional(finite), count: integer }),
	),
});
const aerobicReport = shape({
	version: string,
	periods: shape({
		previous_first: string,
		recent_first: string,
		through: string,
	}),
	milestones: array(
		shape({
			id: string,
			day: string,
			name: string,
			family: string,
			protocol: optional(string),
			revision: integer,
		}),
	),
	window_s: integer,
	environment: string,
	terrain: string,
	axis: string,
	previous: array(aerobicPoint),
	recent: array(aerobicPoint),
	bands: array(
		shape({
			first: integer,
			end: integer,
			recent_count: integer,
			previous_count: integer,
			recent_input: optional(finite),
			previous_input: optional(finite),
			recent_value: optional(finite),
			previous_value: optional(finite),
			recent_range: optional(numericPair),
			previous_range: optional(numericPair),
			change: optional(finite),
			reason: optional(string),
		}),
	),
	curves: array(array(numericPair)),
	excluded: recordOf(integer),
	other_terrain: integer,
	runs: array(aerobicRun),
	matches: recordOf(array(string)),
	progress: additive(
		shape({
			version: string,
			baseline_last: string,
			rolling_days: integer,
			minimum_runs: integer,
			efficiency: aerobicSeries,
			durability: aerobicSeries,
			duration_bands: array(
				shape({
					first: integer,
					end: integer,
					baseline_count: integer,
					recent_count: integer,
				}),
			),
		}),
	),
});
const aerobicTrace = shape({
	recording_id: string,
	selection: integer,
	windows: array(
		shape({
			first: finite,
			end: finite,
			pace: optional(finite),
			hr: optional(finite),
		}),
	),
	gaps: array(numericPair),
	phases: array(
		shape({ recording_id: string, first: finite, end: finite, kind: string }),
	),
	rpe: optional(finite),
	garmin_note: optional(string),
	note: optional(string),
});
export type AerobicReport = Awaited<ReturnType<typeof getAerobicReport>>;
export type AerobicTrace = Awaited<ReturnType<typeof getAerobicTrace>>;
export const getAerobicReport = (query: URLSearchParams, signal: AbortSignal) =>
	read(
		`/aerobic-efficiency?${query}`,
		aerobicReport,
		signal,
		undefined,
		"/training",
		45000,
	);
export const getAerobicTrace = (
	session: string,
	recording: string,
	signal: AbortSignal,
) =>
	read(
		`/aerobic-efficiency/${encodeURIComponent(session)}/trace?${new URLSearchParams({ recording })}`,
		aerobicTrace,
		signal,
		undefined,
		"/training",
	);
