import { lazy, Suspense } from "react";
import { ActivityDetail } from "@/ActivityDetail";
import { ActivityList } from "@/ActivityList";
import { page } from "@/App.styles";
import { Assessments } from "@/Assessments";
import { PeriodIntensity } from "@/Intensity";
import { Performance } from "@/Performance";
import { LegacySessionLink } from "@/Sessions";
import { StatusPage } from "@/Status";
import { TrainingSummary } from "@/TrainingSummary";
import { ZoneEvidencePage } from "@/ZoneEvidence";
import { ZoneSettings } from "@/ZoneSettings";

const AerobicEfficiency = lazy(() => import("@/AerobicEfficiency"));

export function App() {
	const path = window.location.pathname;
	const activity = /^\/activities\/([a-f\d-]+)$/i.exec(path);
	const session = /^\/sessions\/([a-f\d-]+)$/i.exec(path);
	return (
		<>
			<a className="sr-only focus:not-sr-only" href="#content">
				Skip to content
			</a>
			<header className="border-b border-line bg-white">
				<nav
					aria-label="Metron"
					className="mx-auto flex max-w-6xl flex-wrap items-center gap-2 px-5 py-3 sm:gap-6 sm:px-9"
				>
					<a href="/" className="text-lg font-semibold tracking-tight">
						Metron
					</a>
					<a
						href="/"
						aria-current={path === "/" || activity ? "page" : undefined}
						className="rounded-md px-3 py-1.5 text-sm aria-[current=page]:bg-panel"
					>
						Activities
					</a>
					<a
						href="/training"
						aria-current={path.startsWith("/training") ? "page" : undefined}
						className="rounded-md px-3 py-1.5 text-sm aria-[current=page]:bg-panel"
					>
						Training
					</a>
					<a
						href="/performance"
						aria-current={path === "/performance" ? "page" : undefined}
						className="rounded-md px-3 py-1.5 text-sm aria-[current=page]:bg-panel"
					>
						Performance
					</a>
					<a
						href="/status"
						aria-current={path === "/status" ? "page" : undefined}
						className="ml-auto rounded-md px-3 py-1.5 text-sm text-muted aria-[current=page]:bg-panel"
					>
						Local API
					</a>
				</nav>
			</header>
			<main id="content" className={page}>
				{activity ? (
					<ActivityDetail id={activity[1]} />
				) : session || path === "/sessions" ? (
					<LegacySessionLink id={session?.[1]} />
				) : path === "/training" ? (
					<TrainingSummary />
				) : path === "/training/aerobic-efficiency" ? (
					<Suspense fallback={<p role="status">Loading aerobic efficiency…</p>}>
						<AerobicEfficiency />
					</Suspense>
				) : path === "/training/assessments" ? (
					<Assessments />
				) : path === "/training/intensity" ? (
					<PeriodIntensity />
				) : path === "/training/zones/suggestions" ? (
					<ZoneEvidencePage />
				) : path === "/training/zones" ? (
					<ZoneSettings />
				) : path === "/performance" ? (
					<Performance />
				) : path === "/status" ? (
					<StatusPage />
				) : path === "/" ? (
					<ActivityList />
				) : (
					<h1>Page unavailable</h1>
				)}
			</main>
		</>
	);
}
