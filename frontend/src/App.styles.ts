import { css, injectGlobal } from "@emotion/css";

const accent = "#126052";

injectGlobal({
	body: {
		margin: 0,
		background: "#f5f7f6",
		color: "#172e30",
		font: "1rem/1.5 system-ui, sans-serif",
	},
});

export const page = css({
	maxWidth: "32rem",
	margin: "15vh auto",
	padding: "1.5rem",
	"& h1": { fontSize: "2.5rem", letterSpacing: "-0.05em", margin: 0 },
});

export const action = css({
	background: accent,
	color: "white",
	border: "none",
	borderRadius: "0.5rem",
	padding: "0.65rem 1.25rem",
	font: "inherit",
	cursor: "pointer",
	'&[aria-disabled="true"]': { background: "#526966", cursor: "wait" },
	"&:focus-visible": { outline: `3px solid ${accent}`, outlineOffset: 4 },
});
