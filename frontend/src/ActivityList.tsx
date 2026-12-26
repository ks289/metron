import { useCallback, useEffect } from "react";
import * as styles from "@/App.styles";
import { getPage } from "@/api/explorer";
import { distance, duration } from "@/format";
import { useRequest } from "@/useRequest";

export function ActivityList() {
	const query = new URLSearchParams(window.location.search);
	const search = new URLSearchParams(
		[...query].filter(([key, value]) => key !== "focus" && value !== ""),
	).toString();
	const result = useRequest(
		useCallback((signal) => getPage(search, signal), [search]),
	);
	useEffect(() => {
		if (result.phase !== "ready") return;
		const target = new URLSearchParams(location.search).get("focus");
		if (target) document.getElementById(`recording-${target}`)?.focus();
	}, [result]);
	function previous() {
		query.delete("cursor");
		query.delete("focus");
		return `/?${query}`;
	}
	return (
		<>
			<h1 className="mb-6 text-3xl font-semibold tracking-tight">Activities</h1>
			<form className="mb-5 flex flex-wrap items-end gap-3" action="/">
				<label className="grid gap-1 text-sm">
					From
					<input
						className={styles.field}
						name="first"
						type="date"
						defaultValue={query.get("first") ?? ""}
					/>
				</label>
				<label className="grid gap-1 text-sm">
					Through
					<input
						className={styles.field}
						name="last"
						type="date"
						defaultValue={query.get("last") ?? ""}
					/>
				</label>
				<label className="grid gap-1 text-sm">
					Environment
					<select
						className={styles.field}
						name="environment"
						defaultValue={query.get("environment") ?? "all"}
					>
						<option value="all">All</option>
						<option value="indoor">Indoor</option>
						<option value="outdoor">Outdoor</option>
						<option value="unknown">Unknown</option>
					</select>
				</label>
				<button className={styles.action} type="submit">
					Apply filters
				</button>
				<a className="p-2 text-sm text-accent underline" href="/">
					Clear
				</a>
			</form>
			{result.phase === "loading" && <p role="status">Loading recordings…</p>}
			{result.phase === "failed" && (
				<p role="alert">
					Activities unavailable. Check the filters or local backend and{" "}
					<a className="underline" href={location.href}>
						retry
					</a>
					.
				</p>
			)}
			{result.phase === "ready" && (
				<>
					{result.data.undated > 0 &&
						(query.get("first") || query.get("last")) && (
							<p className="mb-3 text-sm text-muted">
								{result.data.undated} recordings with unknown local dates are
								excluded.
							</p>
						)}
					{result.data.items.length === 0 ? (
						<p role="status">No recordings match these filters.</p>
					) : (
						<div className="overflow-x-auto rounded-lg border border-line">
							<table className={styles.table}>
								<thead className="bg-panel text-muted">
									<tr>
										{["Recording", "Date", "Distance", "Timer"].map((label) => (
											<th className={styles.cell} scope="col" key={label}>
												{label}
											</th>
										))}
									</tr>
								</thead>
								<tbody>
									{result.data.items.map((r) => {
										const back = new URLSearchParams(search);
										back.set("focus", r.id);
										const target = new URLSearchParams({
											back: back.toString(),
										});
										return (
											<tr className="hover:bg-panel" key={r.id}>
												<td className={styles.cell}>
													<a
														id={`recording-${r.id}`}
														className="font-medium text-accent hover:underline"
														href={`/activities/${encodeURIComponent(r.id)}?${target}`}
													>
														{r.title}
													</a>
												</td>
												<td className={`${styles.cell} whitespace-nowrap`}>
													{r.local_date ?? `${r.start_at_utc.slice(0, 10)} UTC`}
												</td>
												<td className={styles.cell}>
													{distance(r.distance_m)}
												</td>
												<td className={styles.cell}>
													{duration(r.timer_duration_s)}
												</td>
											</tr>
										);
									})}
								</tbody>
							</table>
						</div>
					)}
					<nav className="mt-4 flex gap-3" aria-label="Activity pages">
						{query.has("cursor") && (
							<a className={styles.action} href={previous()}>
								First page
							</a>
						)}
						{result.data.next_cursor && (
							<a
								className={styles.action}
								href={`/?${new URLSearchParams({ ...Object.fromEntries(new URLSearchParams(search)), cursor: result.data.next_cursor })}`}
							>
								Next page
							</a>
						)}
					</nav>
				</>
			)}
		</>
	);
}
