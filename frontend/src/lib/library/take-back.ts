// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Undo on a message that says what an act did: the one its line has in History. */

import { api } from '$lib/api/client';
import { undoAt, undoneOfRun, type UndoDoor } from '$lib/api/history';
import type { components } from '$lib/api/schema';
import { undoneOf, type ToastWords } from '$lib/components/common/toast-pieces';
import { MOST_PER_WRITE } from '$lib/library/bulk';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

/** Take the act back through its door; `said` is what the message said it did. */
export async function takeBack(door: UndoDoor, said: string): Promise<void> {
	await undoing(undoAt(door, { what: said }));
}

/** Move the files of these moves back, and no others. */
export async function moveBack(moves: readonly string[], said: string): Promise<void> {
	await undoing(movedBack(moves, said));
}

/** The newest moves first, in as many requests as they take. */
async function movedBack(moves: readonly string[], said: string): Promise<ToastWords> {
	let undone = 0;
	let why: string | null = null;
	for (let end = moves.length; end > 0; end -= MOST_PER_WRITE) {
		const done = await api.post<components['schemas']['MovesUndone']>('/moves/undo', {
			body: { move_ids: moves.slice(Math.max(0, end - MOST_PER_WRITE), end) }
		});
		undone += done.undone;
		why ??= done.said ?? null;
	}
	const inPart = moves.length > MOST_PER_WRITE ? undoneOfRun(undone, moves.length) : why;
	return inPart ?? undoneOf({ what: said });
}

async function undoing(taken: Promise<ToastWords>): Promise<void> {
	try {
		toasts.show(await taken);
	} catch (failure) {
		toasts.show("Sift couldn't undo that change", { tone: 'error', failure });
	}
	recorded.changed();
	libraryChanges.changed();
}
