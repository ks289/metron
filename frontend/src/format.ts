export const missing = "Unavailable";
export const distance = (m: number | null) =>
	m === null ? missing : `${(m / 1000).toFixed(2)} km`;
export function duration(s: number | null) {
	if (s === null) return missing;
	const sec = Math.round(s);
	const h = Math.floor(sec / 3600);
	const m = Math.floor(sec / 60) % 60;
	const tail = String(sec % 60).padStart(2, "0");
	return h ? `${h}:${String(m).padStart(2, "0")}:${tail}` : `${m}:${tail}`;
}
export const measurement = (value: number | null, unit: string) =>
	value === null ? missing : `${Math.round(value)} ${unit}`;

export const localDate = (clock: Date) =>
	`${clock.getFullYear()}-${String(clock.getMonth() + 1).padStart(2, "0")}-${String(clock.getDate()).padStart(2, "0")}`;
