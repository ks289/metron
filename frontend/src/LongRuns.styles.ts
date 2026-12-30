export {
	details,
	item,
	link,
	list,
	muted,
	panel,
} from "@/TrainingInsights.styles";
export const timeline = "relative h-4 overflow-hidden rounded-md bg-panel";
export const block = "absolute inset-y-0 rounded";
export const roles: Record<string, string> = {
	warmup: "bg-accent/35",
	cooldown: "bg-accent/35",
	main: "bg-accent/80",
	work: "bg-accent",
	recovery: "bg-accent/25",
	fast_finish: "bg-accent",
};
