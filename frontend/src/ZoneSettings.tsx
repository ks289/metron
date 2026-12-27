import { type FormEvent, useEffect, useRef, useState } from "react";
import { action, field } from "@/App.styles";
import {
	approveZone,
	ExplorerError,
	getZones,
	type ZoneProposal,
	type ZoneVersion,
} from "@/api/explorer";
import * as styles from "@/Intensity.styles";
import { parseFinish } from "@/performanceFormat";
import { useRequest } from "@/useRequest";
import { boundaryText, unitFor, zones } from "@/zoneFormat";

const tracks = ["pace", "hr", "marathon"] as const;
type Track = ZoneVersion["track"];
type Band = [number, number];

function threshold(text: string, track: Track) {
	if (track === "hr") {
		const value = Number(text);
		return Number.isFinite(value) && value > 0 ? value : null;
	}
	const milliseconds = parseFinish(text);
	return milliseconds === null ? null : milliseconds / 1000;
}

function readBand(form: FormData, key: string, track: Track): Band | null {
	const low = String(form.get(`${key}_low`) ?? "").trim();
	const high = String(form.get(`${key}_high`) ?? "").trim();
	if (!low && !high) return null;
	const a = threshold(low, track);
	const b = threshold(high, track);
	if (a === null || b === null || a >= b)
		throw new Error("Enter both band ends in increasing numeric order.");
	return [a, b];
}

function fields(
	form: FormData,
	track: Track,
	versions: ZoneVersion[],
): ZoneProposal {
	const effective_day = String(form.get("effective_day"));
	const source = form.get("source") as ZoneVersion["source"];
	const prior = versions.find(
		(v) => v.track === track && v.effective_day === effective_day,
	);
	const head = versions.find((v) => v.track === track);
	const lt1 = threshold(String(form.get("lt1") ?? ""), track);
	const lt2 = threshold(String(form.get("lt2") ?? ""), track);
	const marathon = readBand(form, "marathon", track);
	const near_lt1 = readBand(form, "lt1_band", track);
	const near_lt2 = readBand(form, "lt2_band", track);
	if (track === "marathon") {
		if (!marathon)
			throw new Error(
				"Enter the faster and slower ends of your marathon-pace band.",
			);
	} else {
		if (
			lt1 === null ||
			lt2 === null ||
			(track === "pace" ? lt1 <= lt2 : lt1 >= lt2)
		)
			throw new Error(
				track === "pace"
					? "LT2 pace must be faster than LT1 pace. Use min:sec per kilometre."
					: "LT2 heart rate must be higher than LT1 heart rate.",
			);
		if (
			(near_lt1 && (lt1 < near_lt1[0] || lt1 > near_lt1[1])) ||
			(near_lt2 && (lt2 < near_lt2[0] || lt2 > near_lt2[1]))
		)
			throw new Error("Each exposure band must contain its threshold.");
	}
	const reason = String(form.get("reason")).trim();
	if (!reason) throw new Error("Enter a reason for the change.");
	return {
		track,
		effective_day,
		source,
		lt1,
		lt2,
		near_lt1,
		near_lt2,
		marathon,
		reason,
		evidence: String(form.get("evidence")).trim() || null,
		supersedes: prior?.revision ?? null,
		expected_revision: head?.revision ?? 0,
	};
}

function BoundaryFields({ track }: { track: Track }) {
	const unit = unitFor(track);
	const pace = track !== "hr";
	const range = (key: string, label: string) => (
		<fieldset className="grid gap-3 rounded-lg border border-line p-3 sm:grid-cols-2">
			<legend className="px-1 text-sm font-medium">{label}</legend>
			<label className={styles.input}>
				{pace ? "Faster" : "Lower"} ({unit})
				<input
					className={field}
					name={`${key}_low`}
					placeholder={pace ? "4:10" : "155"}
					required={track === "marathon"}
				/>
			</label>
			<label className={styles.input}>
				{pace ? "Slower" : "Higher"} ({unit})
				<input
					className={field}
					name={`${key}_high`}
					placeholder={pace ? "4:20" : "165"}
					required={track === "marathon"}
				/>
			</label>
		</fieldset>
	);
	const boundary = (key: string, name: string) => (
		<label className={styles.input}>
			{name} ({unit})
			<input
				required
				className={field}
				name={key}
				placeholder={pace ? "4:30" : "165"}
			/>
		</label>
	);
	return track === "marathon" ? (
		range("marathon", "Marathon-pace band")
	) : (
		<>
			<div className="grid gap-3 sm:grid-cols-2">
				{boundary("lt1", "LT1")}
				{boundary("lt2", "LT2")}
			</div>
			{range("lt1_band", "Near LT1 (optional)")}
			{range("lt2_band", "Near LT2 (optional)")}
		</>
	);
}

function ZoneEditor({ initial }: { initial: ZoneVersion[] }) {
	const [track, setTrack] = useState<Track>("pace");
	const [versions, setVersions] = useState(initial);
	const [preview, setPreview] = useState<ZoneProposal>();
	const [error, setError] = useState("");
	const [feedback, setFeedback] = useState("");
	const [saving, setSaving] = useState(false);
	const pending = useRef<AbortController | null>(null);
	const editor = useRef<HTMLFormElement>(null);
	useEffect(() => () => pending.current?.abort(), []);
	const next =
		preview &&
		versions
			.filter(
				(v) => v.track === track && v.effective_day > preview.effective_day,
			)
			.map((v) => v.effective_day)
			.sort()[0];

	function review(event: FormEvent<HTMLFormElement>) {
		event.preventDefault();
		setError("");
		setFeedback("");
		try {
			setPreview(fields(new FormData(event.currentTarget), track, versions));
		} catch (error) {
			setError(
				error instanceof Error ? error.message : "Review the entered values.",
			);
		}
	}

	async function approve() {
		if (!preview || pending.current) return;
		const request = new AbortController();
		pending.current = request;
		setSaving(true);
		setError("");
		try {
			const saved = await approveZone(preview, request.signal);
			if (request.signal.aborted) return;
			editor.current?.reset();
			setVersions((old) => [
				saved,
				...old.filter(
					(v) => v.track !== saved.track || v.revision !== saved.revision,
				),
			]);
			setPreview(undefined);
			setFeedback(`${zones[saved.track]} version ${saved.revision} approved.`);
		} catch (error) {
			if (request.signal.aborted) return;
			if (error instanceof ExplorerError && error.status === 409) {
				try {
					setVersions(await getZones(request.signal));
					setPreview(undefined);
					setError(
						"Another approval changed this track. Review the draft against the updated history before approving.",
					);
				} catch {
					if (!request.signal.aborted)
						setError(
							"Zone history changed. Reload the page to review the latest versions.",
						);
				}
			} else
				setError(
					"Couldn’t approve this definition. Check the local backend and try again.",
				);
		} finally {
			if (!request.signal.aborted) setSaving(false);
			pending.current = null;
		}
	}

	return (
		<>
			<form className={styles.panel} onSubmit={review} ref={editor}>
				<h2 className="mb-4 text-lg font-semibold">New definition</h2>
				<fieldset className="space-y-4" disabled={preview !== undefined}>
					<div className="grid gap-3 sm:grid-cols-2">
						<label className={styles.input}>
							Track
							<select
								className={field}
								value={track}
								onChange={(e) => setTrack(e.target.value as Track)}
							>
								{tracks.map((key) => (
									<option key={key} value={key}>
										{zones[key]}
									</option>
								))}
							</select>
						</label>
						<label className={styles.input}>
							Effective local date
							<input
								className={field}
								type="date"
								name="effective_day"
								required
							/>
						</label>
					</div>
					<BoundaryFields key={track} track={track} />
					<div className="grid gap-3 sm:grid-cols-2">
						<label className={styles.input}>
							Evidence type
							<select className={field} name="source">
								<option value="manual">Athlete entry</option>
								<option value="field">Field assessment</option>
								<option value="lactate">Lactate test</option>
								<option value="race">Race evidence</option>
							</select>
						</label>
						<label className={styles.input}>
							Evidence note (optional)
							<input className={field} name="evidence" maxLength={1000} />
						</label>
					</div>
					<label className={styles.input}>
						Reason
						<textarea
							className={field}
							name="reason"
							required
							maxLength={500}
						/>
					</label>
					<button className={action} type="submit">
						Review definition
					</button>
				</fieldset>
			</form>
			{preview && (
				<section className={styles.panel} aria-labelledby="review-title">
					<h2 className="font-semibold" id="review-title">
						Approve {zones[preview.track].toLowerCase()} definition
					</h2>
					<p className="mt-2 text-sm">{boundaryText(preview)}</p>
					<p className={styles.small}>
						Applies from {preview.effective_day}
						{next ? ` until ${next} (exclusive)` : " until a later definition"}.
						This can change reports for past recordings.
					</p>
					{preview.supersedes && (
						<p className={styles.small}>
							Supersedes version {preview.supersedes} for this date.
						</p>
					)}
					<div className="mt-3 flex gap-2">
						<button
							type="button"
							disabled={saving}
							className={action}
							onClick={approve}
						>
							{saving ? "Approving…" : "Approve definition"}
						</button>
						<button
							type="button"
							disabled={saving}
							className={action}
							onClick={() => setPreview(undefined)}
						>
							Back to editing
						</button>
					</div>
				</section>
			)}
			{error && <p role="alert">{error}</p>}
			{feedback && <p role="status">{feedback}</p>}
			<section className={styles.panel} aria-labelledby="history-title">
				<h2 id="history-title" className="text-lg font-semibold">
					Approved history
				</h2>
				{versions.length === 0 && (
					<p className={styles.small}>No definitions approved yet.</p>
				)}
				<ul className="mt-2 divide-y divide-line">
					{versions.map((version) => (
						<li className="py-3" key={`${version.track}-${version.revision}`}>
							<p className="font-medium">
								{zones[version.track]} v{version.revision} · effective{" "}
								{version.effective_day}
							</p>
							<p className={styles.small}>{boundaryText(version)}</p>
							<p className={styles.small}>
								{version.reason} · {version.source} evidence
								{version.evidence && ` · ${version.evidence}`}
							</p>
							<p className={styles.small}>
								Approved {new Date(version.approved_at).toLocaleString()}
								{version.supersedes && ` · supersedes v${version.supersedes}`}
							</p>
						</li>
					))}
				</ul>
			</section>
		</>
	);
}

export function ZoneSettings() {
	const result = useRequest(getZones);
	return (
		<div className="space-y-5">
			<header>
				<a className="text-sm text-accent hover:underline" href="/training">
					Back to Training
				</a>
				<h1 className="mt-3 text-3xl font-semibold tracking-tight">
					Zone settings
				</h1>
				<p className={`mt-2 ${styles.small}`}>
					Set effective dates independently for pace, heart rate and marathon
					pace.
				</p>
				<a href="/training/zones/suggestions" className={`mt-3 ${action}`}>
					Suggest starting zones
				</a>
			</header>
			{result.phase === "loading" && (
				<p role="status">Loading zone settings…</p>
			)}
			{result.phase === "failed" && (
				<p role="alert">
					{result.error instanceof ExplorerError &&
					result.error.code === "migration_required"
						? "Apply the local store migration and restart Metron."
						: "Zone settings unavailable. Check the local backend."}
				</p>
			)}
			{result.phase === "ready" && <ZoneEditor initial={result.data} />}
		</div>
	);
}
