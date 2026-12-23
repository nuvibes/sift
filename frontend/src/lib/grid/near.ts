/*
 * Told once an element comes within `NEAR_SCREENS` of what its scrolling box shows, the distance
 * the wall mounts its tiles at, so a page several screenfuls deep asks for the pictures somebody
 * can see and the next half screen, not every picture on it.
 */
import type { Attachment } from 'svelte/attachments';

import { scrollParent } from './cards.svelte';
import { NEAR_SCREENS } from './justify';

interface Watching {
	observer: IntersectionObserver;
	told: Map<Element, () => void>;
}

/*
 * One observer per scrolling box: the box is the root, because an ancestor that scrolls clips
 * what the viewport's margin would reach.
 */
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

/** How many elements wait to come near, across every box. */
export function waitingCount(): number {
	let count = 0;
	for (const held of byRoot.values()) count += held.told.size;
	return count;
}

/**
 * Counts everything waiting inside `box` as near at once, for a box painted from rather than
 * scrolled to: what is laid out for a picture may never come near a screen.
 */
export function nearNow(box: Element): void {
	for (const [root, held] of [...byRoot]) {
		for (const [element, tell] of [...held.told]) {
			if (!box.contains(element)) continue;
			forget(root, element);
			tell();
		}
	}
}

/**
 * Calls `onnear` once the element is near the screen. Where nothing can observe (a test without
 * an observer, an old browser) it is near immediately, so a picture is never withheld for good.
 */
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
