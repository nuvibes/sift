// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Undo on a message that says what an act did: the one its line has in History. */

import { undoAt, type UndoDoor } from '$lib/api/history';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

/** Take the act back through its door; `said` is what the message said it did. */
export async function takeBack(door: UndoDoor, said: string): Promise<void> {
	try {
		toasts.show(await undoAt(door, { what: said }));
	} catch (failure) {
		toasts.show("Sift couldn't undo that change", { tone: 'error', failure });
	}
	recorded.changed();
	libraryChanges.changed();
}
