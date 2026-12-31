import type { PerformanceResult, ResultFields } from "@/api/explorer";

export const LADDER = [1500, 3000, 5000, 10000, 21097.5, 42195] as const;
export const distanceName = (metres: number) =>
	metres === 1500 ? "1500 m" : `${metres / 1000} km`;
export const timingLabel = (value: string) =>
	({
		chip: "Chip time",
		gun: "Gun time",
		self_timed: "Self-timed",
		unknown: "Timing basis unknown",
	})[value] ?? value;

export function clockDuration(time: number, precision = 0) {
	const scale = 10 ** precision;
	const quantised = Math.round(time * scale);
	const seconds = Math.floor(quantised / scale);
	const tail = String(seconds % 60).padStart(2, "0");
	const fraction = precision
		? `.${String(quantised % scale).padStart(precision, "0")}`
		: "";
	return `${Math.floor(seconds / 3600)}:${String(Math.floor(seconds / 60) % 60).padStart(2, "0")}:${tail}${fraction}`;
}

export function parseFinish(input: string) {
	const parts = input.trim().split(":");
	if (parts.length < 2 || parts.length > 3) return null;
	const seconds = parts.pop() ?? "";
	if (
		!/^\d{1,2}(\.\d{1,3})?$/.test(seconds) ||
		Number(seconds) >= 60 ||
		parts.some((part) => !/^\d{1,4}$/.test(part))
	)
		return null;
	const [hours, minutes] =
		parts.length === 2 ? parts.map(Number) : [0, Number(parts[0])];
	if (parts.length === 2 && minutes >= 60) return null;
	const value =
		(hours * 3600 + minutes * 60) * 1000 + Math.round(Number(seconds) * 1000);
	return value > 0 && value <= 604800000 ? value : null;
}

export type ResultDraft = Omit<
	ResultFields,
	"distance_mm" | "finish_ms" | "other_official_ms"
> & { metres: string; finish: string; alternate: string };

export function draftFor(result: PerformanceResult): ResultDraft {
	const {
		distance_mm,
		finish_ms,
		other_official_ms,
		result_id: _id,
		revision: _revision,
		saved_at: _saved,
		...fields
	} = result;
	return {
		...fields,
		metres: String(distance_mm / 1000),
		finish: clockDuration(finish_ms / 1000, finish_ms % 1000 ? 3 : 0),
		alternate:
			other_official_ms === null
				? ""
				: clockDuration(
						other_official_ms / 1000,
						other_official_ms % 1000 ? 3 : 0,
					),
	};
}

export function capture(draft: ResultDraft): ResultFields | null {
	const { metres, finish, alternate, ...fields } = draft;
	const finish_ms = parseFinish(finish);
	const distance_mm = Math.round(Number(metres) * 1000);
	const official = fields.timing === "chip" || fields.timing === "gun";
	const other_official_ms =
		official && alternate.trim() ? parseFinish(alternate) : null;
	if (
		!/^\d+(\.\d{1,3})?$/.test(metres) ||
		distance_mm <= 0 ||
		distance_mm > 1e9 ||
		finish_ms === null ||
		(official && alternate.trim() && other_official_ms === null)
	)
		return null;
	return { ...fields, distance_mm, finish_ms, other_official_ms };
}

export function resultTime(milliseconds: number) {
	return clockDuration(milliseconds / 1000, milliseconds % 1000 ? 3 : 0);
}

export function resultLabel(result: PerformanceResult) {
	return `${result.event_name} · ${result.event_day} · ${distanceName(result.distance_mm / 1000)} · ${resultTime(result.finish_ms)}`;
}
