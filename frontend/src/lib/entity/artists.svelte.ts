// SPDX-License-Identifier: AGPL-3.0-or-later
import { api, ApiError, type ApiPath } from '$lib/api/client';
import type { Verb } from '$lib/components/common/verbs';
import { rememberFacetNames } from '$lib/components/shell/facet-labels';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export const ARTIST_NAME_LIMIT = 200;

export const ARTIST_FIELD = 'artists';

interface ArtistRef {
	id: string;
	name: string;
}

export const RENAME_SAYS =
	"This changes the artist's name on every Song. If another artist already has that name, Sift merges them.";

class ArtistRename {
	artist = $state<ArtistRef | null>(null);
	open = $state(false);
	typed = $state('');

	ask(artist: ArtistRef): void {
		this.artist = artist;
		this.typed = artist.name;
		this.open = true;
	}

	async save(): Promise<void> {
		const artist = this.artist;
		const wanted = this.typed.trim();
		if (!artist || !wanted || wanted === artist.name) return;
		try {
			await api.put(`/artists/${artist.id}` as ApiPath, { body: { name: wanted } });
		} catch (error) {
			toasts.show(
				error instanceof ApiError && error.status === 404
					? 'No Song you can see credits that artist anymore'
					: "Sift couldn't save that name",
				{ tone: 'error', failure: error }
			);
			return;
		}
		rememberFacetNames(ARTIST_FIELD, [{ value: artist.id, label: wanted, count: 0 }]);
		libraryChanges.changed();
		const href = `/songs?${new URLSearchParams({ [ARTIST_FIELD]: artist.id })}`;
		const named = { text: wanted, kind: 'artist', id: artist.id, href };
		toasts.show(['Renamed to ', named, ' on every Song'], { tone: 'success' });
	}
}

export const artistRename = new ArtistRename();

export function artistVerbs(artist: ArtistRef, isAdmin: boolean): Verb[] {
	if (!isAdmin) return [];
	return [
		{
			id: 'rename',
			label: 'Rename',
			icon: 'edit_square',
			run: () => artistRename.ask(artist)
		}
	];
}
