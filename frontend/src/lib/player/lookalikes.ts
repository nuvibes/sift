import { untrack } from 'svelte';
import { findSimilar, type SimilarPage } from '$lib/search/semantic.svelte';
import { arrivals, libraryChanges, mine } from '$lib/library/changes.svelte';

export const HELD_FILES = 16;

export const HELD_MS = 120_000;

interface Held {
	page: SimilarPage;
	at: number;
	moment: string;
}

const held = new Map<string, Held>();

function moment(): string {
	return untrack(() => `${libraryChanges.generation}:${arrivals.generation}:${mine.generation}`);
}

export async function lookalikes(id: string, signal?: AbortSignal): Promise<SimilarPage> {
	const now = Date.now();
	const then = moment();
	const found = held.get(id);
	if (found && found.moment === then && now - found.at < HELD_MS) return found.page;
	const page = await findSimilar(id, signal);
	held.delete(id);
	held.set(id, { page, at: now, moment: then });
	while (held.size > HELD_FILES) held.delete(held.keys().next().value as string);
	return page;
}

export function forgetLookalikes(): void {
	held.clear();
}
