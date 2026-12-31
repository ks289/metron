import { type ReactNode, useId } from "react";
import * as styles from "@/CalculationInfo.styles";

export function CalculationInfo({
	name,
	children,
}: {
	name: string;
	children: ReactNode;
}) {
	const id = useId();
	return (
		<>
			<button
				type="button"
				aria-label={`Explain ${name}`}
				popoverTarget={id}
				className={styles.trigger}
			>
				<svg
					aria-hidden="true"
					width="16"
					height="16"
					viewBox="0 0 16 16"
					fill="none"
					stroke="currentColor"
					strokeWidth="1.4"
				>
					<circle cx="8" cy="8" r="7" />
					<path d="M8 7.5v4M8 4.5v.25" strokeLinecap="round" />
				</svg>
			</button>
			<span popover="auto" id={id} className={styles.popover}>
				<strong className="mb-1 block">{name}</strong>
				{children}
			</span>
		</>
	);
}
