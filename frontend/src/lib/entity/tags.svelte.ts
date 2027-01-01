import { coverBody, type CoverMore } from '$lib/entity/cover-frame';
import { overFiles, type Files, type FilesWritten } from '$lib/library/bulk';
import type { FilesAdded } from '$lib/library/files-added';
import { api } from '$lib/api/client';
import { recorded } from '$lib/library/changes.svelte';
import { PICK_PAGE } from '$lib/search/frequent.svelte';
import type { components } from '$lib/api/schema';
import { ENTITY_OPINION_SORTS, UNIVERSAL_SORTS } from '$lib/grid/sort-state.svelte';
import { asked } from '$lib/grid/anchor';
import { fillHeld, type CardPaging } from '$lib/grid/cards.svelte';
import { pageByCategory, type ListedTag } from './tags-by-category';

export type Tag = components['schemas']['TagView'];

type TagsAnswer = FilesAdded &
	Partial<Pick<components['schemas']['TagsAssigned'], 'decision_ids' | 'tag'>>;
export type TagsAssigned = FilesWritten & TagsAnswer;

export const TAGS_PER_PAGE = 60;

interface InTree {
	depth: number;
	within: string | null;
}

export function underParents<
	T extends { id: string; parent_id?: string | null; parent_name?: string | null }
>(page: readonly T[]): Array<T & InTree> {
	const here = new Set(page.map((one) => one.id));
	const children = new Map<string, T[]>();
	for (const one of page) {
		if (one.parent_id && here.has(one.parent_id) && one.parent_id !== one.id) {
			children.set(one.parent_id, [...(children.get(one.parent_id) ?? []), one]);
		}
	}
	const placed = new Set<string>();
	const out: Array<T & InTree> = [];
	const place = (one: T, depth: number, within: string | null) => {
		if (placed.has(one.id)) return;
		placed.add(one.id);
		out.push({ ...one, depth, within });
		for (const child of children.get(one.id) ?? []) place(child, depth + 1, null);
	};
	for (const one of page) {
		const underOneHere = !!one.parent_id && here.has(one.parent_id) && one.parent_id !== one.id;
		if (!underOneHere) place(one, 0, one.parent_name ?? null);
	}
	for (const one of page) place(one, 0, one.parent_name ?? null);
	return out;
}

export class Tags {
	items = $state<ListedTag[]>([]);
	loading = $state(false);
	failed = $state(false);
	failure = $state<unknown>(null);
	loaded = $state(false);

	forget(): void {
		this.items = [];
		this.total = 0;
		this.loaded = false;
	}

	#generation = 0;

	#settled(): void {
		this.#generation += 1;
	}

	total = $state(0);
	sort = $state<string>('largest');

	narrowing = $state<Record<string, string[]>>({});

	at = $state(0);

	async fill(
		paging: CardPaging,
		sort: string = this.sort,
		narrowing: Record<string, string[]> = this.narrowing,
		prefix = '',
		grouped = false
	): Promise<void> {
		const generation = ++this.#generation;
		this.sort = sort;
		this.narrowing = narrowing;
		await fillHeld(
			this,
			paging,
			JSON.stringify([sort, narrowing, prefix, grouped]),
			(ask): Promise<{ items: ListedTag[]; total: number; offset: number }> => {
				const question = { ...narrowing, prefix, anywhere: 'true', sort };
				if (grouped) return pageByCategory(question, ask);
				return api.get<components['schemas']['TagList']>('/tags', {
					query: { ...question, ...asked(ask) }
				});
			},
			(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset }),
			() => generation === this.#generation
		);
	}

	async load(
		prefix = '',
		offset = 0,
		limit = 200,
		sort = this.sort,
		narrowing: Record<string, string[]> = this.narrowing,
		from: string | null = null
	): Promise<void> {
		const generation = ++this.#generation;
		this.loading = true;
		this.failed = false;
		this.sort = sort;
		this.narrowing = narrowing;
		try {
			const page = await api.get<components['schemas']['TagList']>('/tags', {
				query: { ...narrowing, prefix, limit, sort, ...(from === null ? { offset } : { from }) }
			});
			if (generation !== this.#generation) return;
			this.items = page.items;
			this.total = page.total;
			this.at = page.offset;
			this.loaded = true;
		} catch (error) {
			if (generation !== this.#generation) return;
			[this.failed, this.failure] = [true, error];
		} finally {
			if (generation === this.#generation) this.loading = false;
		}
	}

	async choices(
		prefix = '',
		limit = PICK_PAGE
	): Promise<{ items: Array<Tag & InTree>; total: number }> {
		const page = await api.get<components['schemas']['TagList']>('/tags', {
			query: { prefix, limit, offset: 0, sort: 'name_az' }
		});
		const named = page.items.filter((one) => !one.locked);
		return { items: underParents(named), total: page.total - (page.items.length - named.length) };
	}

	async create(name: string): Promise<Tag> {
		const created = await api.post<Tag>('/tags', { body: { name } });
		this.#settled();
		this.items = [...this.items, created].sort(byUseThenName);
		this.total += 1;
		return created;
	}

	async rename(id: string, name: string): Promise<Tag> {
		const existing = this.items.find((tag) => tag.id === id);
		const named = (to: string) =>
			(this.items = this.items
				.map((tag) => (tag.id === id ? { ...tag, name: to } : tag))
				.sort(byUseThenName));
		if (existing) named(name);
		let updated: Tag;
		try {
			updated = await api.put<Tag>(`/tags/${id}`, { body: { name } });
			this.#settled();
		} catch (error) {
			if (existing) named(existing.name);
			throw error;
		}
		const merged = { ...updated, asset_count: existing?.asset_count ?? updated.asset_count };
		this.items = this.items.map((tag) => (tag.id === id ? merged : tag)).sort(byUseThenName);
		return merged;
	}

	async update(
		id: string,
		record: {
			name: string;
			description: string;
			category: string;
			aliases: string[];
			parent: string;
		}
	): Promise<Tag> {
		const updated = await api.put<Tag>(`/tags/${id}`, { body: record });
		this.#settled();
		const existing = this.items.find((tag) => tag.id === id);
		const merged = { ...updated, asset_count: existing?.asset_count ?? updated.asset_count };
		this.items = this.items.map((tag) => (tag.id === id ? merged : tag)).sort(byUseThenName);
		return merged;
	}

	async remove(id: string): Promise<void> {
		await api.del<void>(`/tags/${id}`);
		this.#settled();
		const held = this.items.length;
		this.items = this.items.filter((tag) => tag.id !== id);
		if (this.items.length < held) this.total = Math.max(0, this.total - 1);
	}

	async setFavorite(id: string, favorite: boolean): Promise<void> {
		const state = await api.put<components['schemas']['TagStateView']>(`/tags/${id}/favorite`, {
			body: { favorite }
		});
		this.#settled();
		this.#settle(id, state);
	}

	async setRating(id: string, rating: number | null): Promise<void> {
		const state = await api.put<components['schemas']['TagStateView']>(`/tags/${id}/rating`, {
			body: { rating }
		});
		this.#settled();
		this.#settle(id, state);
	}

	async setCover(
		id: string,
		assetId: string | null,
		atMs: number | null = null,
		more?: CoverMore
	): Promise<Tag> {
		const tag = await api.put<Tag>(`/tags/${id}/cover`, {
			body: coverBody(assetId, atMs, more)
		});
		this.items = this.items.map((held) => (held.id === id ? tag : held));
		return tag;
	}

	async uploadCover(id: string, file: File): Promise<Tag> {
		const form = new FormData();
		form.set('file', file);
		const tag = await api.post<Tag>(`/tags/${id}/cover-picture`, { body: form });
		this.items = this.items.map((held) => (held.id === id ? tag : held));
		return tag;
	}

	#settle(id: string, state: components['schemas']['TagStateView']): void {
		this.items = this.items.map((tag) => (tag.id === id ? { ...tag, ...state } : tag));
	}

	async assign(
		files: Files,
		tagIds: string[],
		add = true,
		newName?: string
	): Promise<TagsAssigned> {
		const receipts: string[] = [];
		let tag: TagsAssigned['tag'];
		const done = await overFiles(files, async (asked) => {
			const answer = await api.post<TagsAnswer>('/assets/tags', {
				body: {
					...asked,
					tag_ids: tag ? [...tagIds, tag.id] : tagIds,
					add,
					...(newName && !tag ? { new_name: newName } : {}),
					...(receipts.length > 0 ? { decision_ids: [...receipts] } : {})
				}
			});
			receipts.push(...(answer.decision_ids ?? []).filter((one) => !receipts.includes(one)));
			tag ??= answer.tag;
			return answer;
		});
		recorded.changed();
		void this.load();
		return {
			...done,
			...(receipts.length > 0 ? { decision_ids: receipts } : {}),
			...(tag ? { tag } : {})
		};
	}

	async one(id: string): Promise<Tag> {
		return api.get<Tag>(`/tags/${id}`);
	}

	byId(id: string): Tag | undefined {
		return this.items.find((tag) => tag.id === id);
	}

	matching(prefix: string): Tag[] {
		const needle = prefix.trim().toLowerCase();
		if (!needle) return this.items;
		return this.items.filter((tag) => tag.name.toLowerCase().startsWith(needle));
	}
}

function byUseThenName(a: Tag, b: Tag): number {
	if (a.asset_count !== b.asset_count) return b.asset_count - a.asset_count;
	return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
}

export const TAG_ORDERS: readonly { value: string; label: string }[] = [
	...UNIVERSAL_SORTS,
	...ENTITY_OPINION_SORTS
];

export const tags = new Tags();
