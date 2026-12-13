/*
 * A file's lookalikes, held for a while after they are read: the strip under a file is drawn
 * again whenever the view around it is (the panel widened, the mini player closed), and the same
 * file asks nothing new until the library moves or the answer is a couple of minutes old.
 */

import { untrack } from 'svelte';
import { findSimilar, type SimilarPage } from '$lib/search/semantic.svelte';
import { arrivals, libraryChanges, mine } from '$lib/library/changes.svelte';

/** How many files' answers are held, the latest kept. */
export const HELD_FILES = 16;

/** How long an answer serves: a fingerprint finished meanwhile rings no bell. */
export const HELD_MS = 120_000;

interface Held {
	page: SimilarPage;
	at: number;
	moment: string;
}

const held = new Map<string, Held>();

/* What the library was when an answer was read: any file in or out, or anything shared, hidden
   or deleted, makes every held answer old. */
function moment(): string {
	return untrack(() => `${libraryChanges.generation}:${arrivals.generation}:${mine.generation}`);
}

/** This file's lookalikes, from what is held when it is still good, else asked for. */
export async function lookalikes(id: string, signal?: AbortSignal): Promise<SimilarPage> {
	const now = Date.now();
	const then = moment();
	const found = held.get(id);
	if (found && found.moment === then && now - found.at < HELD_MS) return found.page;
	const page = await findSimilar(id, signal);
	held.delete(id);
	/* The moment it was asked at: a change during the read leaves the answer old. */
	held.set(id, { page, at: now, moment: then });
	while (held.size > HELD_FILES) held.delete(held.keys().next().value as string);
	return page;
}

/** Nothing held: for a test that draws the strip afresh. */
export function forgetLookalikes(): void {
	held.clear();
}
