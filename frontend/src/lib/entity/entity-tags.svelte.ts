import { api } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { tags as tagStore } from '$lib/entity/tags.svelte';
import { pickRow } from '$lib/entity/entity-picture';
import type { VerbPick } from '$lib/components/common/verbs';
import type { components } from '$lib/api/schema';
import { counted } from '$lib/entity/entity-counts';

type EntityTag =
	| components['schemas']['TagOnEntity']
	| components['schemas']['TagOnCollection']
	| components['schemas']['TagOnPhotoSet'];

export type EntityKind = 'people' | 'sites' | 'collections' | 'photo-sets';

class EntityTags {
	items = $state<EntityTag[]>([]);

	#generation = 0;

	async load(kind: EntityKind, id: string): Promise<void> {
		const mine = ++this.#generation;
		try {
			const found = await api.get<EntityTag[]>(`/${kind}/${id}/tags`);
			if (mine !== this.#generation) return;
			this.items = found;
		} catch {
			if (mine === this.#generation) this.items = [];
		}
	}

	async set(kind: EntityKind, id: string, tagId: string, add: boolean): Promise<void> {
		const mine = ++this.#generation;
		const held = await api.post<EntityTag[]>(`/${kind}/${id}/tags`, {
			body: { tag_id: tagId, add }
		});
		if (mine !== this.#generation) return;
		this.items = held;
	}

	forget(): void {
		this.#generation += 1;
		this.items = [];
	}
}

export const entityTags = new EntityTags();

export async function tagMany(
	kind: EntityKind,
	ids: readonly string[],
	tagIds: readonly string[],
	add = true
): Promise<void> {
	for (const id of ids) {
		for (const tagId of tagIds) {
			await api.post(`/${kind}/${id}/tags`, { body: { tag_id: tagId, add } });
		}
	}
}

export function tagPickerFor(kind: EntityKind, many: string, done: () => void): VerbPick {
	return {
		kind: 'tag',
		plural: 'Tags',
		ask: async (typed: string) => {
			const asked = await tagStore.choices(typed);
			return {
				choices: asked.items.map((tag) => pickRow('tag', tag)),
				more: Math.max(0, asked.total - asked.items.length)
			};
		},
		pick: async (ids, choice) => {
			let went = 0;
			try {
				for (const id of ids) {
					await tagMany(kind, [id], [choice.id]);
					went += 1;
				}
				toasts.show(ids.length === 1 ? 'Tagged' : `Tagged ${counted(ids.length)} ${many}`);
				done();
				return 'landed';
			} catch (error) {
				toasts.show("Sift couldn't add that Tag", { tone: 'error', failure: error });
				return went === 0 ? 'refused' : 'partly';
			}
		},
		create: async (name: string) => {
			const made = await tagStore.create(name);
			return { id: made.id, name: made.name };
		}
	};
}
