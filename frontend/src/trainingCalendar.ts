import type { PeriodMethod } from "@/api/explorer";

const utc = (day: string) => new Date(`${day}T00:00:00Z`);
const isoDay = (day: Date) => day.toISOString().slice(0, 10);

export function validDay(day: string | null): day is string {
	if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day) || day < "0001-01-01")
		return false;
	const parsed = utc(day);
	return Number.isFinite(parsed.getTime()) && isoDay(parsed) === day;
}

export function periodEnd(day: string, method: PeriodMethod) {
	const date = utc(day);
	if (method === "month") date.setUTCMonth(date.getUTCMonth() + 1, 0);
	else date.setUTCDate(date.getUTCDate() + ((7 - date.getUTCDay()) % 7));
	return isoDay(date);
}

export function previousEnd(end: string, method: PeriodMethod) {
	const date = utc(end);
	date.setUTCDate(method === "week" ? date.getUTCDate() - 7 : 0);
	return isoDay(date);
}

export function endLabel(day: string) {
	return utc(day).toLocaleDateString("en-GB", {
		day: "numeric",
		month: "short",
		year: "numeric",
		timeZone: "UTC",
	});
}
