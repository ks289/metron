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
	field_notes: array(
		shape({ field: string, code: string, source_field: string }),
	),
});
const detail = shape({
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
});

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

async function read<T>(path: string, schema: Schema<T>, signal: AbortSignal) {
	const response = await fetch(`/api/v1/activities${path}`, {
		signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
		cache: "no-store",
		redirect: "error",
	});
	const body: unknown = await response.json();
	if (!response.ok) {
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
	smooth: boolean,
	signal: AbortSignal,
) =>
	read(
		`/${encodeURIComponent(id)}/stream?selection=${selection}&signal=${metric}&start_s=${start}&smooth=${smooth}`,
		stream,
		signal,
	);
