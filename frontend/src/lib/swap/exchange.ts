// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from '$lib/api/schema';
import type { SwapKind } from './mode.svelte';

export type ExchangePick = Omit<components['schemas']['Chosen'], 'kind' | 'name'> & {
	kind: SwapKind;
	name: string;
};

const KEY = 'sift.swap-exchange-picks';

const KINDS: ReadonlySet<string> = new Set<SwapKind>([
	'asset',
	'person',
	'site',
	'tag',
	'collection',
	'photo_set',
	'song'
]);

export function keepExchangePicks(sessionId: string, picks: readonly ExchangePick[]): void {
	try {
		sessionStorage.setItem(KEY, JSON.stringify({ session: sessionId, picks }));
	} catch {}
}

export function takeExchangePicks(sessionId: string): ExchangePick[] {
	let raw: string | null;
	try {
		raw = sessionStorage.getItem(KEY);
	} catch {
		return [];
	}
	if (!raw) return [];
	try {
		const kept = JSON.parse(raw) as { session?: unknown; picks?: unknown };
		if (kept.session !== sessionId || !Array.isArray(kept.picks)) return [];
		sessionStorage.removeItem(KEY);
		return kept.picks.filter(
			(one): one is ExchangePick =>
				typeof one === 'object' &&
				one !== null &&
				KINDS.has(one.kind) &&
				typeof one.id === 'string' &&
				typeof one.name === 'string'
		);
	} catch {
		return [];
	}
}
