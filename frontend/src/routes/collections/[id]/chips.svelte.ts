/* The tags on the Collection in view, as every other kind of thing carries them. */
/* LIVE: followed by routes/collections/[id]/+page.svelte (read for each Collection it is about) */
import { api } from '$lib/api/client';
import type { Tag } from '$lib/entity/tags.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export class CollectionTags {
	held = $state<Tag[]>([]);
	/* Raised by each read and by each tag put on or off, so a slower read cannot undo either. */
	#asked = 0;

	async read(id: string): Promise<void> {
		const ask = (this.#asked += 1);
		this.held = [];
		try {
			const held = await api.get<Tag[]>(`/collections/${id}/tags`);
			if (ask === this.#asked) this.held = held;
		} catch {
			// No chips: the page is readable without them.
		}
	}

	/** Put a tag on or take it off; `still` says whether the page is about that Collection yet. */
	async set(id: string, tagId: string, add: boolean, still: () => boolean): Promise<void> {
		try {
			const held = await api.post<Tag[]>(`/collections/${id}/tags`, {
				body: { tag_id: tagId, add }
			});
			if (!still()) return;
			this.#asked += 1;
			this.held = held;
		} catch (error) {
			toasts.show(add ? "Sift couldn't add that Tag" : "Sift couldn't remove that Tag", {
				tone: 'error',
				failure: error
			});
		}
	}
}
