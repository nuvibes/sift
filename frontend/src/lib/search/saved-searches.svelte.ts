import { SvelteMap } from 'svelte/reactivity';
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { libraryChanges, mine, WalkingPace } from '$lib/library/changes.svelte';
import { asNamedFilters } from '$lib/search/query-parts';

type KeptName = components['schemas']['KeptNameOut'];

export type SavedSearch = Omit<components['schemas']['SavedSearchOut'], 'named' | 'opens_wall'> & {
	named?: KeptName[];
	opens_wall?: string | null;
};

const SAID = new SvelteMap<string, string>();

const THING: Record<string, string> = {
	tags: 'a Tag',
	people: 'a Person',
	sites: 'a Site',
	platforms: 'a Site',
	collections: 'a Collection',
	photo_sets: 'a Photo Set',
	songs: 'a Song',
	song: 'a Song',
	in: 'a folder',
	folder: 'a folder'
};

const AN_ID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

export function goneLabel(field: string, value: string): string {
	const thing = THING[field] ?? 'a thing';
	const which = field === 'people' ? 'who' : 'that';
	return AN_ID.test(value)
		? `${thing} ${which} no longer exists`
		: `${thing} named ${value} no longer exists`;
}

function remember(named: readonly KeptName[]): void {
	for (const one of named) {
		SAID.set(`${one.field} ${one.value}`, one.name ?? goneLabel(one.field, one.value));
	}
}

export function keptValueLabel(field: string, value: string): string | undefined {
	return SAID.get(`${field} ${value}`);
}

export const ASSET_WALL = 'asset';

class SavedSearches {
	items = $state<SavedSearch[]>([]);
	loaded = $state(false);
	busy = $state(false);
	#writes = 0;

	on(kind: string): SavedSearch[] {
		return this.items.filter((item) => (item.kind ?? ASSET_WALL) === kind);
	}

	async ensure(): Promise<void> {
		if (this.loaded || this.busy) return;
		await this.reload();
	}

	async reload(): Promise<void> {
		this.busy = true;
		try {
			for (;;) {
				const since = this.#writes;
				const answer = await api.get<components['schemas']['SavedSearches']>('/search/saved');
				if (since !== this.#writes) continue;
				const items = await Promise.all(
					answer.items.map(async (item) => ({ ...item, query: await asNamedFilters(item.query) }))
				);
				if (!this.loaded || JSON.stringify(items) !== JSON.stringify(this.items))
					this.items = items;
				SAID.clear();
				for (const item of answer.items) remember(item.named ?? []);
				this.loaded = true;
				return;
			}
		} finally {
			this.busy = false;
		}
	}

	async save(name: string, query: string, kind: string = ASSET_WALL): Promise<void> {
		this.#writes += 1;
		await api.post('/search/saved', {
			body: { name, kind, query: await asNamedFilters(asAQuestion(query)) }
		});
		await this.reload();
	}

	async rename(id: string, name: string): Promise<void> {
		this.#writes += 1;
		const before = this.items;
		this.items = this.items.map((item) => (item.id === id ? { ...item, name } : item));
		try {
			await api.patch(`/search/saved/${id}`, { body: { name } });
		} catch (failure) {
			this.items = before;
			throw failure;
		}
	}

	editing = $state<{ id: string; name: string; draft: string; kind: string } | null>(null);

	async update(name: string, query: string, kind: string = ASSET_WALL): Promise<void> {
		await this.save(name, query, kind);
	}

	opening(wall: string): SavedSearch | undefined {
		return this.items.find((item) => item.opens_wall === wall);
	}

	async openWith(id: string, wall: string | null): Promise<void> {
		this.#writes += 1;
		await api.put(`/search/saved/${id}/opens-with`, { body: { wall } });
		await this.reload();
	}

	async remove(id: string): Promise<void> {
		this.#writes += 1;
		this.items = this.items.filter((item) => item.id !== id);
		await api.del(`/search/saved/${id}`);
	}
}

export function asAQuestion(query: string): string {
	const params = new URLSearchParams(query);
	params.delete('from');
	params.delete('offset');
	return params.toString();
}

export const savedSearches = new SavedSearches();

const savedPace = new WalkingPace(() =>
	savedSearches.loaded ? savedSearches.reload() : undefined
);
mine.subscribe(savedPace);

libraryChanges.subscribe(savedPace);
