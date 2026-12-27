import type { ZoneVersion } from "@/api/explorer";

export const zones = {
	pace: "Pace",
	hr: "Heart rate",
	marathon: "Marathon pace",
} satisfies Record<ZoneVersion["track"], string>;

export function zoneValue(value: number, track: ZoneVersion["track"]) {
	if (track === "hr") return String(value);
	const millis = Math.round(value * 1000);
	const minutes = Math.floor(millis / 60000);
	const seconds = String(Math.floor(millis / 1000) % 60).padStart(2, "0");
	const fragment =
		millis % 1000
			? `.${String(millis % 1000)
					.padStart(3, "0")
					.replace(/0+$/, "")}`
			: "";
	return `${minutes}:${seconds}${fragment}`;
}

export const unitFor = (track: ZoneVersion["track"]) =>
	track === "hr" ? "bpm" : "min/km";

export function boundaryText(
	version: Pick<
		ZoneVersion,
		"track" | "lt1" | "lt2" | "near_lt1" | "near_lt2" | "marathon"
	>,
) {
	const text = (value: number) => zoneValue(value, version.track);
	const band = (range: [number, number]) =>
		`${text(range[0])}–${text(range[1])} ${unitFor(version.track)}`;
	if (version.marathon) return band(version.marathon);
	if (version.lt1 === null || version.lt2 === null) return "No boundaries";
	return [
		`LT1 ${text(version.lt1)} · LT2 ${text(version.lt2)} ${unitFor(version.track)}`,
		version.near_lt1 && `Near LT1 ${band(version.near_lt1)}`,
		version.near_lt2 && `Near LT2 ${band(version.near_lt2)}`,
	]
		.filter(Boolean)
		.join(" · ");
}
