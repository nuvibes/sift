// SPDX-License-Identifier: AGPL-3.0-or-later

import { thing } from '$lib/components/common/toast-pieces';
import { leaveFor } from '$lib/shell/navigation.svelte';
import type { StillHere } from '$lib/shell/still-here';
import { toasts } from '$lib/shell/toasts.svelte';

const KINDS = {
	person: { noun: 'Person', wall: '/people' },
	site: { noun: 'Site', wall: '/sites' },
	tag: { noun: 'Tag', wall: '/tags' },
	photo_set: { noun: 'Photo Set', wall: '/photo-sets' },
	song: { noun: 'Song', wall: '/songs' },
	collection: { noun: 'Collection', wall: '/collections' }
};

export async function deleteFromPage(
	kind: keyof typeof KINDS,
	one: { id: string; name: string } | null,
	remove: (id: string) => Promise<unknown>,
	here: StillHere
): Promise<void> {
	if (!one) return;
	const { id, name } = one;
	const { noun, wall } = KINDS[kind];
	try {
		await remove(id);
	} catch (error) {
		toasts.show([thing(kind, id, name), " couldn't be deleted"], { tone: 'error', failure: error });
		return;
	}
	toasts.show(`Deleted the ${noun} ${name}. This didn't delete any files.`, { tone: 'success' });
	if (here(id)) await leaveFor(wall);
}
