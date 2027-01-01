import type { Attachment } from 'svelte/attachments';

export const FOOT = ['swap', 'player', 'selection', 'toasts'] as const;

type FootLayer = (typeof FOOT)[number];

const standing = new Map<FootLayer, Map<Element, number>>();

function publish(): void {
	const root = document.documentElement;
	let px = 0;
	let gaps = 0;
	for (const layer of FOOT) {
		root.style.setProperty(
			`--foot-under-${layer}`,
			gaps === 0 ? '0px' : `calc(${px}px + ${gaps} * var(--space-2))`
		);
		const tall = Math.max(0, ...(standing.get(layer)?.values() ?? []));
		if (tall > 0) {
			px += tall;
			gaps += 1;
		}
	}
	root.style.setProperty('--foot-stands', gaps > 0 ? '1' : '0');
}

export function standsAtTheFoot(layer: FootLayer): Attachment<HTMLElement> {
	return (node) => {
		const heights = standing.get(layer) ?? new Map<Element, number>();
		standing.set(layer, heights);
		const measure = () => {
			heights.set(node, node.offsetHeight);
			publish();
		};
		const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
		observer?.observe(node);
		measure();
		return () => {
			observer?.disconnect();
			heights.delete(node);
			publish();
		};
	};
}
