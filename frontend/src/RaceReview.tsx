import { field } from "@/App.styles";
import * as styles from "@/Performance.styles";
import type { ResultDraft } from "@/performanceFormat";

const groups = {
	Conditions: ["Hot", "Cold", "Windy", "Humid", "Wet"],
	Course: ["Flat", "Rolling", "Hilly", "Technical", "Congested"],
	"Limiting factors": ["Pacing", "Fuelling", "Fatigue", "Illness", "Terrain"],
	Context: [
		"Fitness improved since",
		"Untapered",
		"Tune-up race",
		"Interrupted preparation",
	],
};

export function RaceReview({
	draft,
	update,
}: {
	draft: ResultDraft;
	update: <K extends keyof ResultDraft>(key: K, value: ResultDraft[K]) => void;
}) {
	const tags = draft.tags ?? [];
	return (
		<div className="grid gap-4 border-t border-line pt-4 sm:col-span-2">
			<div>
				<h3 className="font-semibold">Race review · optional</h3>
				<p className={styles.secondary}>
					Choose Representative to include this finish in the recent ladder.
					Your PB stays on record either way.
				</p>
			</div>
			<div className="grid gap-3 sm:grid-cols-3">
				<label className={styles.input}>
					Effort
					<select
						className={field}
						value={draft.effort ?? ""}
						onChange={(e) => update("effort", e.target.value || null)}
					>
						<option value="">Unrated</option>
						{["Maximal", "Hard", "Controlled", "Training effort"].map((v) => (
							<option key={v}>{v}</option>
						))}
					</select>
				</label>
				<label className={styles.input}>
					Execution
					<select
						className={field}
						value={draft.execution ?? ""}
						onChange={(e) =>
							update("execution", Number(e.target.value) || null)
						}
					>
						<option value="">Unrated</option>
						{[1, 2, 3, 4, 5].map((v) => (
							<option key={v} value={v}>
								{v} / 5
							</option>
						))}
					</select>
				</label>
				<label className={styles.input}>
					Current relevance
					<select
						className={field}
						value={draft.relevance ?? ""}
						onChange={(e) => update("relevance", e.target.value || null)}
					>
						<option value="">Unreviewed</option>
						{["Representative", "Context only", "Unsure"].map((v) => (
							<option key={v}>{v}</option>
						))}
					</select>
				</label>
			</div>
			{Object.entries(groups).map(([name, options]) => (
				<fieldset key={name}>
					<legend className={styles.secondary}>{name}</legend>
					<div className="mt-1 flex flex-wrap gap-2">
						{options.map((option) => {
							const active = tags.includes(option);
							return (
								<button
									type="button"
									key={option}
									className={styles.chip}
									aria-pressed={active}
									onClick={() =>
										update(
											"tags",
											active
												? tags.filter((t) => t !== option)
												: [...tags, option],
										)
									}
								>
									{active ? "✓ " : ""}
									{option}
								</button>
							);
						})}
					</div>
				</fieldset>
			))}
		</div>
	);
}
