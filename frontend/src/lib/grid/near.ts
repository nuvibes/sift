import type { Attachment } from 'svelte/attachments';

import { scrollParent } from './cards.svelte';
import { NEAR_SCREENS } from './justify';

interface Watching {
	observer: IntersectionObserver;
	told: Map<Element, () => void>;
}

const byRoot = new Map<Element | null, Watching>();

function watching(root: Element | null): Watching {
	const held = byRoot.get(root);
	if (held) return held;
	const told = new Map<Element, () => void>();
	const observer = new IntersectionObserver(
		(entries) => {
			for (const entry of entries) {
				if (!entry.isIntersecting) continue;
				const tell = told.get(entry.target);
				forget(root, entry.target);
				tell?.();
			}
		},
		{ root, rootMargin: `${NEAR_SCREENS * 100}% 0px`, threshold: [0] }
	);
	const made = { observer, told };
	byRoot.set(root, made);
	return made;
}

function forget(root: Element | null, element: Element): void {
	const held = byRoot.get(root);
	if (!held || !held.told.delete(element)) return;
	held.observer.unobserve(element);
	if (held.told.size > 0) return;
	held.observer.disconnect();
	byRoot.delete(root);
}

export function waitingCount(): number {
	let count = 0;
	for (const held of byRoot.values()) count += held.told.size;
	return count;
}

export function nearNow(box: Element): void {
	for (const [root, held] of [...byRoot]) {
		for (const [element, tell] of [...held.told]) {
			if (!box.contains(element)) continue;
			forget(root, element);
			tell();
		}
	}
}

export function whenNear(onnear: () => void): Attachment<HTMLElement> {
	return (element) => {
		if (typeof IntersectionObserver === 'undefined') {
			onnear();
			return;
		}
		const box = scrollParent(element);
		const root = box === document.documentElement ? null : box;
		const held = watching(root);
		held.told.set(element, onnear);
		held.observer.observe(element);
		return () => forget(root, element);
	};
}
