import { SvelteMap } from 'svelte/reactivity';
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

type NamedKind = 'tag' | 'person' | 'site' | 'collection' | 'photo_set' | 'song';

const MOST_NAMED = 100;

function keyOf(kind: NamedKind, id: string): string {
	return `${kind}:${id}`;
}

const said = new SvelteMap<string, string | null>();

export async function askNames(kind: NamedKind, ids: readonly string[]): Promise<void> {
	const wanted = [...new Set(ids)].slice(0, MOST_NAMED);
	if (wanted.length === 0) return;
	let answer: components['schemas']['NamesNow'];
	try {
		answer = await api.get<components['schemas']['NamesNow']>('/search/names-now', {
			query: { kind, id: wanted }
		});
	} catch {
		return;
	}
	if (!Array.isArray(answer?.items)) return;
	const named = new Map(answer.items.map((one) => [one.id, one.name]));
	for (const id of wanted) said.set(keyOf(kind, id), named.get(id) ?? null);
}

export function nameNow(kind: NamedKind, id: string): string | null | undefined {
	return said.get(keyOf(kind, id));
}
