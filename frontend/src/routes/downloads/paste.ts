// SPDX-License-Identifier: AGPL-3.0-or-later

import { lines } from './queue.svelte';

export function holdsALink(text: string): boolean {
	return lines(text).some((one) => /^https?:\/\//i.test(one));
}

export function forTheScreen(target: EventTarget | null): boolean {
	if (!(target instanceof HTMLElement)) return true;
	return target.closest('input, textarea') === null && !target.isContentEditable;
}

export function intoBox(already: string, pasted: string): string {
	const kept = already.trim();
	const link = pasted.trim();
	return kept ? `${kept}\n${link}` : link;
}

export const SHARED = ['url', 'text', 'title'] as const;

export function sharedLink(query: Pick<URLSearchParams, 'get'>): string | null {
	for (const name of SHARED) {
		const found = /https?:\/\/[^\s<>"]+/i.exec(query.get(name) ?? '');
		if (found) return found[0].replace(/[.,;:!?'\u2019\u201d]+$/, '');
	}
	return null;
}
