import { coverBody, type CoverMore } from '$lib/entity/cover-frame';
import { overFiles, type Files, type FilesAsked, type FilesWritten } from '$lib/library/bulk';
import type { FilesAdded } from '$lib/library/files-added';
import { api } from '$lib/api/client';
import { session } from '$lib/shell/session.svelte';
import { recorded } from '$lib/library/changes.svelte';
import { PICK_PAGE } from '$lib/search/frequent.svelte';
import { FIELDS } from '$lib/search/search.svelte';
import type { components } from '$lib/api/schema';
import type { ReadonlyURL } from '$app/state';
import { ENTITY_OPINION_SORTS, UNIVERSAL_SORTS } from '$lib/grid/sort-state.svelte';
import { asked } from '$lib/grid/anchor';
import { fillHeld, type CardPaging } from '$lib/grid/cards.svelte';
import type { RowSource } from '$lib/grid/grid.svelte';
import { Reads } from '$lib/grid/reads';

export type Collection = components['schemas']['CollectionSummary'];

export type CollectionItem = components['schemas']['CollectionItem'];

export function contentsAsked(url: ReadonlyURL): Record<string, string[]> {
	const asked: Record<string, string[]> = {};
	for (const name of ['q', ...FIELDS]) {
		const values = url.searchParams.getAll(name).filter((value) => value.trim());
		if (values.length > 0) asked[name] = values;
	}
	return asked;
}

export type CollectionContents = components['schemas']['CollectionContents'];

export function contentsSource(id: string): RowSource {
	return {
		path: `/collections/${id}/items`,
		anchored: false,
		kept: { collections: id },
		sorts: null,
		filterable: true
	};
}

export const COLLECTIONS_PER_PAGE = 60;

export class Collections {
	items = $state<Collection[]>([]);
	loading = $state(false);
	failed = $state(false);
	failure = $state<unknown>(null);
	loaded = $state(false);

	forget(): void {
		this.items = [];
		this.total = 0;
		this.loaded = false;
	}

	#reads = new Reads();

	total = $state(0);
	sort = $state<string>('name_az');

	narrowing = $state<Record<string, string[]>>({});

	at = $state(0);

	async fill(
		paging: CardPaging,
		sort: string = this.sort,
		narrowing: Record<string, string[]> = this.narrowing,
		prefix = ''
	): Promise<void> {
		const reading = this.#reads.begin();
		this.sort = sort;
		this.narrowing = narrowing;
		await fillHeld(
			this,
			paging,
			JSON.stringify([sort, narrowing, prefix]),
			(ask) =>
				api.get<components['schemas']['CollectionList']>('/collections', {
					query: { ...narrowing, prefix, anywhere: 'true', sort, ...asked(ask) }
				}),
			(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset }),
			reading
		);
	}

	async load(
		offset = 0,
		limit = 200,
		sort = this.sort,
		narrowing: Record<string, string[]> = this.narrowing,
		prefix = '',
		from: string | null = null
	): Promise<void> {
		const reading = this.#reads.begin();
		this.loading = true;
		this.failed = false;
		this.sort = sort;
		this.narrowing = narrowing;
		try {
			await reading.settle(
				() =>
					api.get<components['schemas']['CollectionList']>('/collections', {
						query: { ...narrowing, limit, sort, prefix, ...(from === null ? { offset } : { from }) }
					}),
				(page) => {
					this.items = page.items;
					this.total = page.total;
					this.at = page.offset;
					this.loaded = true;
				}
			);
		} catch (error) {
			if (!reading.latest()) return;
			[this.failed, this.failure] = [true, error];
		} finally {
			if (reading.latest()) this.loading = false;
		}
	}

	async choices(prefix = '', limit = PICK_PAGE): Promise<{ items: Collection[]; total: number }> {
		const page = await api.get<components['schemas']['CollectionList']>('/collections', {
			query: {
				prefix,
				limit,
				offset: 0,
				sort: 'name_az',
				...(session.isAdmin ? {} : { mine: 'yes' })
			}
		});
		const named = page.items.filter((one) => !one.locked);
		return { items: named, total: page.total - (page.items.length - named.length) };
	}

	async create(name: string): Promise<Collection> {
		const created = await api.post<Collection>('/collections', { body: { name } });
		this.#reads.wrote();
		this.items = [...this.items, created].sort(byName);
		this.total += 1;
		return created;
	}

	async remove(id: string): Promise<void> {
		await api.del<void>(`/collections/${id}`);
		this.#reads.wrote();
		const held = this.items.length;
		this.items = this.items.filter((one) => one.id !== id);
		if (this.items.length < held) this.total = Math.max(0, this.total - 1);
	}

	async setFavorite(id: string, favorite: boolean): Promise<void> {
		const state = await api.put<components['schemas']['CollectionStateView']>(
			`/collections/${id}/favorite`,
			{ body: { favorite } }
		);
		this.#settle(id, state);
	}

	async setRating(id: string, rating: number | null): Promise<void> {
		const state = await api.put<components['schemas']['CollectionStateView']>(
			`/collections/${id}/rating`,
			{ body: { rating } }
		);
		this.#settle(id, state);
	}

	#settle(id: string, state: components['schemas']['CollectionStateView']): void {
		this.#reads.wrote();
		this.items = this.items.map((one) => (one.id === id ? { ...one, ...state } : one));
	}

	async setVault(id: string, vault: boolean): Promise<void> {
		await api.put<void>(`/collections/${id}/vault`, { body: { vault } });
		await this.load();
	}

	async add(id: string, files: Files): Promise<FilesWritten> {
		return await overFiles(files, (asked) => this.#edit(id, asked, 'add'));
	}

	async removeItems(id: string, files: Files): Promise<FilesWritten> {
		return await overFiles(files, (asked) => this.#edit(id, asked, 'remove'));
	}

	async #edit(id: string, asked: FilesAsked, action: string): Promise<FilesAdded> {
		const done = await api.post<FilesAdded>(`/collections/${id}/items`, {
			body: { ...asked, action }
		});
		recorded.changed();
		await this.load();
		return done;
	}

	async setCover(
		id: string,
		assetId: string | null,
		atMs: number | null = null,
		more?: CoverMore
	): Promise<Collection> {
		const updated = await api.put<Collection>(`/collections/${id}/cover`, {
			body: coverBody(assetId, atMs, more)
		});
		this.#reads.wrote();
		this.items = this.items.map((one) => (one.id === id ? updated : one));
		return updated;
	}

	async uploadCover(id: string, file: File): Promise<Collection> {
		const form = new FormData();
		form.set('file', file);
		const updated = await api.post<Collection>(`/collections/${id}/cover-picture`, {
			body: form
		});
		this.#reads.wrote();
		this.items = this.items.map((one) => (one.id === id ? updated : one));
		return updated;
	}

	async contents(
		id: string,
		limit = 200,
		offset = 0,
		narrowing: Readonly<Record<string, readonly string[]>> = {}
	): Promise<CollectionContents> {
		return await api.get<CollectionContents>(`/collections/${id}/items`, {
			query: { ...narrowing, limit, offset }
		});
	}

	async one(id: string): Promise<Collection> {
		return await api.get<Collection>(`/collections/${id}`);
	}

	byId(id: string): Collection | undefined {
		return this.items.find((one) => one.id === id);
	}
}

function byName(a: Collection, b: Collection): number {
	return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
}

export const COLLECTION_ORDERS: readonly { value: string; label: string }[] = [
	...UNIVERSAL_SORTS,
	...ENTITY_OPINION_SORTS
];

export const collections = new Collections();
