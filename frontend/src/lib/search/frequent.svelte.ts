import { api } from '$lib/api/client';
import { interfaceState, rereadInterfaceState } from '$lib/shell/interface-state.svelte';

export type FrequentKind = 'collection' | 'photo_set' | 'person' | 'site' | 'tag' | 'song';

const FREQUENT_KINDS: readonly FrequentKind[] = [
	'collection',
	'photo_set',
	'person',
	'site',
	'tag',
	'song'
];

export const FREQUENT_KEPT = 50;

export const RECENT_SHOWN = 5;

export const PICK_PAGE = 60;

export interface Named {
	id: string;
	name: string;
}

interface Picked extends Named {
	used: number;
}

function keyFor(kind: FrequentKind): string {
	return `frequent.${kind}`;
}

const picks = $state<Record<string, Picked[]>>({});

let reading: Promise<void> | null = null;

function parse(raw: string | undefined): Picked[] {
	if (raw === undefined || raw === '') return [];
	try {
		const read: unknown = JSON.parse(raw);
		if (!Array.isArray(read)) return [];
		const kept: Picked[] = [];
		for (const one of read) {
			if (one === null || typeof one !== 'object' || Array.isArray(one)) continue;
			const entry = one as Record<string, unknown>;
			const id = entry.id;
			const name = entry.name ?? '';
			const used = entry.used ?? 1;
			if (typeof id !== 'string' || id === '') continue;
			if (typeof name !== 'string') continue;
			if (typeof used !== 'number' || !Number.isFinite(used) || used < 1) continue;
			kept.push({ id, name, used: Math.floor(used) });
		}
		return kept;
	} catch {
		return [];
	}
}

export function recallPicks(): Promise<void> {
	if (reading) return reading;
	reading = (async () => {
		let state: Record<string, string> = {};
		try {
			state = await interfaceState();
		} catch {
			for (const kind of FREQUENT_KINDS) picks[kind] ??= [];
			return;
		}
		for (const kind of FREQUENT_KINDS) {
			if (picks[kind] === undefined) picks[kind] = parse(state[keyFor(kind)]);
		}
	})();
	return reading;
}

export function noteUse(kind: FrequentKind, choice: Named): void {
	const held = picks[kind] ?? [];
	const before = held.find((one) => one.id === choice.id);
	const next: Picked = {
		id: choice.id,
		name: choice.name || (before?.name ?? ''),
		used: (before?.used ?? 0) + 1
	};
	const kept = [next, ...held.filter((one) => one.id !== choice.id)].slice(0, FREQUENT_KEPT);
	picks[kind] = kept;

	void api
		.put('/settings/interface', { body: { state: { [keyFor(kind)]: JSON.stringify(kept) } } })
		.catch(() => {});
}

export function remembered(kind: FrequentKind): readonly Named[] {
	return (picks[kind] ?? []).slice(0, RECENT_SHOWN);
}

export function forgetUse(kind: FrequentKind): void {
	delete picks[kind];
	reading = null;
	rereadInterfaceState();
	void api
		.put('/settings/interface', { body: { state: { [keyFor(kind)]: null } } })
		.catch(() => {});
}
