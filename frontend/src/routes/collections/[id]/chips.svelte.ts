/* LIVE: followed by routes/collections/[id]/+page.svelte (read for each Collection it is about) */
import { api } from '$lib/api/client';
import type { Tag } from '$lib/entity/tags.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export class CollectionTags {
	held = $state<Tag[]>([]);
	#asked = 0;

	async read(id: string): Promise<void> {
		const ask = (this.#asked += 1);
		this.held = [];
		try {
			const held = await api.get<Tag[]>(`/collections/${id}/tags`);
			if (ask === this.#asked) this.held = held;
		} catch {}
	}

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
