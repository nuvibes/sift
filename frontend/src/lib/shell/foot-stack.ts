/*
 * What stands at the foot of the window, bottom first. Each layer publishes its height, and each
 * sits clear of every layer under it (`--foot-under-<layer>`), so a later one never draws over an
 * earlier one. The player and the selection bar stand on a page's own footer as well, so the
 * messages over them clear it too (`--foot-stands`: 1 while anything is under them).
 */
import type { Attachment } from 'svelte/attachments';

export const FOOT = ['swap', 'player', 'selection', 'toasts'] as const;

type FootLayer = (typeof FOOT)[number];

/* Per layer, the height of each element standing in it; a layer is as tall as its tallest. */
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

/** Puts an element in its layer for as long as it is drawn, following its height. */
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
