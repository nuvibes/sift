// SPDX-License-Identifier: AGPL-3.0-or-later

const HOLD_FOR_MS = 1500;

const bodies = new Set<HTMLElement>();

export function scrollingBody(element: HTMLElement): () => void {
	bodies.add(element);
	return () => {
		bodies.delete(element);
	};
}

export interface KeptPlace {
	at: number;
	past: number;
}

interface Keeper {
	capture: () => KeptPlace | null;
	place: (kept: KeptPlace) => boolean;
}

const keepers = new WeakMap<HTMLElement, Keeper>();

export function keptBy(element: HTMLElement, keeper: Keeper): () => void {
	keepers.set(element, keeper);
	return () => {
		keepers.delete(element);
	};
}

function isAPlace(value: unknown): value is KeptPlace {
	return typeof value === 'object' && value !== null && 'at' in value && 'past' in value;
}

function innermost(): HTMLElement | null {
	let found: HTMLElement | null = null;
	let deepest = -1;
	for (const element of bodies) {
		if (!element.isConnected) continue;
		let depth = 0;
		for (let node = element.parentElement; node; node = node.parentElement) depth += 1;
		if (depth > deepest) {
			deepest = depth;
			found = element;
		}
	}
	return found;
}

let holding: number | null = null;
let wanted: number | KeptPlace = 0;
let until = 0;
let grownTo = -1;

const GIVES_UP_ON = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;
const LISTEN = { capture: true, passive: true } as const;

export const pageScroll = {
	toTop(): void {
		release();
		const body = innermost();
		if (body) body.scrollTop = 0;
	},

	capture(): number | KeptPlace {
		if (holding !== null) return wanted;
		const body = innermost();
		const kept = body && keepers.get(body)?.capture();
		return kept ?? Math.round(body?.scrollTop ?? 0);
	},

	restore(top: unknown): void {
		release();
		if (isAPlace(top)) wanted = top;
		else if (typeof top !== 'number' || !Number.isFinite(top) || top <= 0) return;
		else wanted = top;
		grownTo = -1;
		until = now() + HOLD_FOR_MS;
		for (const name of GIVES_UP_ON) window.addEventListener(name, release, LISTEN);
		holding = requestAnimationFrame(hold);
	}
};

function hold(): void {
	const body = innermost();
	if (typeof wanted !== 'number') {
		const keeper = body ? keepers.get(body) : undefined;
		if (keeper?.place(wanted)) return release();
		if (keeper) until = now() + HOLD_FOR_MS;
	} else if (body) {
		const range = body.scrollHeight - body.clientHeight;
		if (range >= wanted) {
			if (Math.round(body.scrollTop) !== wanted) body.scrollTop = wanted;
		} else if (range > grownTo) {
			grownTo = range;
			until = now() + HOLD_FOR_MS;
		}
	}
	if (now() >= until) {
		release();
		return;
	}
	holding = requestAnimationFrame(hold);
}

function release(): void {
	if (holding === null) return;
	cancelAnimationFrame(holding);
	holding = null;
	for (const name of GIVES_UP_ON) window.removeEventListener(name, release, LISTEN);
}

function now(): number {
	return typeof performance === 'object' ? performance.now() : Date.now();
}
