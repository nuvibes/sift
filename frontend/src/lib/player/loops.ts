// SPDX-License-Identifier: AGPL-3.0-or-later
/* Deleting loops, over a selection or one, in one request for the lot. */

import { counted } from '$lib/entity/entity-counts';
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { thing, type ToastWords } from '$lib/components/common/toast-pieces';
import { announceSkipped } from '$lib/library/bulk';
import { toasts } from '$lib/shell/toasts.svelte';

/** Names the LOOP: a bare "Delete" beside a video would read as removing the file. */
export function forgetLabel(count: number): string {
	return count === 1 ? 'Delete this Loop' : `Delete ${counted(count)} Loops`;
}

type Forgotten = components['schemas']['LoopsForgotten'];

/** The one Loop by its name, or by the file it was cut from, or how many. A loop saved as a file
 * is a file too, so the words say no file was touched. */
export function forgottenWords({ changed, only }: Pick<Forgotten, 'changed' | 'only'>): ToastWords {
	const kept = ". This didn't delete any files.";
	if (only?.name) return [`Deleted the Loop ${only.name}${kept}`];
	if (only?.file_name)
		return ['Deleted a Loop of ', thing('asset', only.asset_id, only.file_name), kept];
	return changed === 1 ? `Deleted a Loop${kept}` : `Deleted ${counted(changed)} Loops${kept}`;
}

/**
 * Rows leave the screen on the server's word: a loop somebody else made is skipped, not removed.
 */
export async function forgetLoops(ids: string[], gone: (id: string) => void): Promise<void> {
	try {
		const done = await api.post<Forgotten>('/loops/forget', { body: { loop_ids: ids } });
		for (const id of ids) gone(id);
		if (done.changed > 0) toasts.show(forgottenWords(done), { tone: 'success' });
		announceSkipped(done, 'Loop');
	} catch (error) {
		toasts.show("Sift couldn't delete the Loops", { tone: 'error', failure: error });
	}
}
