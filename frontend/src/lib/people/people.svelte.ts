import { coverBody, type CoverMore } from '$lib/entity/cover-frame';
import { overChunks } from '$lib/library/bulk';
import type { FilesAdded } from '$lib/library/files-added';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';
import { api, type ApiPath } from '$lib/api/client';
import { PICK_PAGE } from '$lib/search/frequent.svelte';
import type { components } from '$lib/api/schema';
import { asked } from '$lib/grid/anchor';
import { fillHeld, type CardPaging } from '$lib/grid/cards.svelte';
import { Reads } from '$lib/grid/reads';

function coverOf(
	site: Site
): Pick<Site, 'cover_asset_id' | 'cover_upload_id' | 'cover_at_ms' | 'cover_frame'> {
	return {
		cover_asset_id: site.cover_asset_id,
		cover_upload_id: site.cover_upload_id,
		cover_at_ms: site.cover_at_ms,
		cover_frame: site.cover_frame
	};
}

function held(row: object | undefined, fields: string[]): Record<string, unknown> {
	const all = new Map<string, unknown>(Object.entries(row ?? {}));
	return Object.fromEntries(fields.map((field) => [field, all.get(field)]));
}

export type Person = components['schemas']['PersonView'];

export type Alias = components['schemas']['AliasView'];

export type Site = components['schemas']['SiteView'];

export type Link = components['schemas']['sift__slices__people__models__LinkView'];

export type PeopleAssigned = FilesAdded &
	Pick<components['schemas']['PeopleAssigned'], 'decision_ids' | 'faces'> &
	Partial<Pick<components['schemas']['PeopleAssigned'], 'person'>>;

export type SiteAssigned = FilesAdded & Pick<components['schemas']['SiteAssigned'], 'decision_ids'>;

type AliasMatch = components['schemas']['AliasMatchView'];

type PeoplePage = components['schemas']['PeopleList'];

export const PEOPLE_PER_PAGE = 60;

export type EntitySort = string;

export async function peopleNamed(typed: string, limit = PICK_PAGE): Promise<Person[]> {
	const prefix = typed.trim();
	if (!prefix) return [];
	const page = await api.get<PeoplePage>('/people', {
		query: { prefix, anywhere: 'true', limit: String(limit), offset: '0' }
	});
	return page.items;
}

export class People {
	items = $state<Person[]>([]);
	loading = $state(false);
	failed = $state(false);
	failure = $state<unknown>(null);
	loaded = $state(false);
	total = $state(0);
	at = $state(0);

	forget(): void {
		this.items = [];
		this.total = 0;
		this.at = 0;
		this.loaded = false;
	}

	#reads = new Reads();

	sort = $state<EntitySort>('largest');

	narrowing = $state<Record<string, string[]>>({});

	async fill(
		paging: CardPaging,
		sort: EntitySort = this.sort,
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
				api.get<PeoplePage>('/people', { query: { ...narrowing, prefix, sort, ...asked(ask) } }),
			(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset }),
			reading
		);
	}

	async load(
		prefix = '',
		offset = 0,
		limit = PEOPLE_PER_PAGE,
		sort: EntitySort = this.sort,
		from: string | null = null,
		narrowing: Record<string, string[]> = this.narrowing
	): Promise<void> {
		const reading = this.#reads.begin();
		this.sort = sort;
		this.narrowing = narrowing;
		this.loading = true;
		this.failed = false;
		try {
			await reading.settle(
				() =>
					api.get<PeoplePage>('/people', {
						query: {
							...narrowing,
							prefix,
							limit: String(limit),
							sort,
							...(from === null ? { offset: String(offset) } : { from })
						}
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

	async create(
		name: string,
		vault = false,
		more?: {
			notes: string | null;
			record: Record<string, unknown>;
			aliases: string[];
			links: string[];
		}
	): Promise<Person> {
		const created = await api.post<Person>('/people', { body: { name, vault, ...(more ?? {}) } });
		this.#reads.wrote();
		if (!created.vault) {
			this.items = [...this.items, created].sort(bySeenThenName);
			this.total += 1;
		}
		return created;
	}

	async update(
		id: string,
		name: string,
		vault: boolean,
		notes?: string | null,
		record?: Record<string, unknown>,
		lists?: { aliases: string[]; links: string[] }
	): Promise<Person> {
		const body: Record<string, unknown> = { name, vault };
		if (notes !== undefined) body.notes = notes;
		if (record !== undefined) body.record = record;
		if (lists !== undefined) {
			body.aliases = lists.aliases;
			body.links = lists.links;
		}
		const updated = await api.put<Person>(`/people/${id}`, { body });
		this.#reads.wrote();
		const existing = this.items.find((person) => person.id === id);
		const merged = { ...updated, asset_count: existing?.asset_count ?? updated.asset_count };
		if (merged.vault) {
			await this.load();
			return merged;
		}
		this.items = this.items
			.map((person) => (person.id === id ? merged : person))
			.sort(bySeenThenName);
		return merged;
	}

	async setFavorite(id: string, favorite: boolean): Promise<void> {
		await this.#state(id, `/people/${id}/favorite`, { favorite });
	}

	async setRating(id: string, rating: number | null): Promise<void> {
		await this.#state(id, `/people/${id}/rating`, { rating });
	}

	async setVault(id: string, vault: boolean): Promise<void> {
		await api.put<void>(`/people/${id}/vault`, { body: { vault } });
		this.#reads.wrote();
		libraryChanges.changed();
	}

	async setCover(
		id: string,
		assetId: string | null,
		atMs: number | null = null,
		more?: CoverMore
	): Promise<Person> {
		const updated = await api.put<Person>(`/people/${id}/cover`, {
			body: coverBody(assetId, atMs, more)
		});
		return this.#tookACover(id, updated);
	}

	async uploadCover(id: string, file: File): Promise<Person> {
		const form = new FormData();
		form.set('file', file);
		return this.#tookACover(
			id,
			await api.post<Person>(`/people/${id}/cover-picture`, { body: form })
		);
	}

	#tookACover(id: string, updated: Person): Person {
		const existing = this.items.find((person) => person.id === id);
		const merged = { ...updated, asset_count: existing?.asset_count ?? updated.asset_count };
		this.#reads.wrote();
		this.items = this.items.map((person) => (person.id === id ? merged : person));
		return merged;
	}

	async #state(id: string, path: ApiPath, body: Record<string, unknown>): Promise<void> {
		const before = held(this.byId(id), Object.keys(body));
		this.#apply(id, body);
		try {
			this.#apply(id, await api.put<components['schemas']['EntityStateView']>(path, { body }));
		} catch (error) {
			this.#apply(id, before);
			throw error;
		}
	}

	#apply(id: string, patch: Record<string, unknown>): void {
		this.#reads.wrote();
		this.items = this.items.map((person) => (person.id === id ? { ...person, ...patch } : person));
	}

	async remove(id: string): Promise<void> {
		await api.del<void>(`/people/${id}`);
		this.#reads.wrote();
		const held = this.items.length;
		this.items = this.items.filter((person) => person.id !== id);
		if (this.items.length < held) this.total = Math.max(0, this.total - 1);
	}

	async assign(
		assetIds: string[],
		personIds: string[],
		add = true,
		newName?: string
	): Promise<PeopleAssigned> {
		const receipts: string[] = [];
		let faces = 0;
		let person: PeopleAssigned['person'] | undefined;
		const done = await overChunks(assetIds, async (chunk) => {
			const answer = await api.post<PeopleAssigned>('/assets/people', {
				body: {
					asset_ids: chunk,
					person_ids: person ? [...personIds, person.id] : personIds,
					add,
					...(newName && !person ? { new_name: newName } : {}),
					...(add && receipts.length > 0 ? { decision_ids: [...receipts] } : {})
				}
			});
			receipts.push(...answer.decision_ids.filter((one) => !receipts.includes(one)));
			faces += answer.faces;
			person ??= answer.person;
			return answer;
		});
		recorded.changed();
		await this.load();
		return { ...done, decision_ids: receipts, faces, ...(person ? { person } : {}) };
	}

	async filedUnder(assetIds: string[], siteIds: string[], add = true): Promise<SiteAssigned> {
		const receipts: string[] = [];
		const done = await overChunks(assetIds, async (chunk) => {
			const answer = await api.post<SiteAssigned>('/assets/sites', {
				body: { asset_ids: chunk, site_ids: siteIds, add }
			});
			receipts.push(...answer.decision_ids);
			return answer;
		});
		recorded.changed();
		return { ...done, decision_ids: receipts };
	}

	async resolve(term: string): Promise<AliasMatch> {
		return api.get<AliasMatch>('/people/resolve', { query: { term } });
	}

	async aliases(personId: string): Promise<Alias[]> {
		return api.get<Alias[]>(`/people/${personId}/aliases`);
	}

	async addAlias(personId: string, alias: string): Promise<Alias> {
		return api.post<Alias>(`/people/${personId}/aliases`, { body: { alias } });
	}

	async links(personId: string): Promise<Link[]> {
		return api.get<Link[]>(`/people/${personId}/links`);
	}

	async addLink(personId: string, url: string): Promise<Link> {
		return api.post<Link>(`/people/${personId}/links`, { body: { url } });
	}

	async removeLink(personId: string, linkId: string): Promise<void> {
		await api.del<void>(`/people/${personId}/links/${linkId}`);
	}

	async removeAlias(personId: string, aliasId: string): Promise<void> {
		await api.del<void>(`/people/${personId}/aliases/${aliasId}`);
	}

	async choices(prefix = '', limit = PICK_PAGE): Promise<{ items: Person[]; total: number }> {
		const page = await api.get<PeoplePage>('/people', {
			query: { prefix, anywhere: 'true', limit, offset: 0, sort: 'name_az' }
		});
		const named = page.items.filter((one) => !one.locked);
		return { items: named, total: page.total - (page.items.length - named.length) };
	}

	async one(id: string): Promise<Person> {
		return api.get<Person>(`/people/${id}`);
	}

	async several(ids: string[]): Promise<Person[]> {
		return Promise.all(ids.map((id) => this.one(id)));
	}

	byId(id: string): Person | undefined {
		return this.items.find((person) => person.id === id);
	}

	matching(prefix: string): Person[] {
		const needle = prefix.trim().toLowerCase();
		if (!needle) return this.items;
		return this.items.filter((person) => person.name.toLowerCase().startsWith(needle));
	}

	async matchingAnywhere(
		term: string,
		narrowing: Record<string, string[]> = {},
		limit = 200
	): Promise<Person[]> {
		const page = await api.get<PeoplePage>('/people', {
			query: { ...narrowing, prefix: term, anywhere: 'true', limit: String(limit) }
		});
		return page.items;
	}
}

export class PeopleSearch {
	matches = $state<Person[] | null>(null);
	searched = $state('');
	searching = $state(false);
	#asked = 0;
	#ask: (term: string) => Promise<Person[]>;

	constructor(ask: (term: string) => Promise<Person[]>) {
		this.#ask = ask;
	}

	async run(typed: string): Promise<boolean> {
		const mine = ++this.#asked;
		const wanted = typed.trim();
		if (!wanted) {
			this.matches = null;
			this.searched = '';
			this.searching = false;
			return true;
		}
		this.searching = true;
		try {
			const found = await this.#ask(wanted);
			if (mine !== this.#asked) return false;
			this.matches = found;
			this.searched = wanted;
			return true;
		} catch (error) {
			if (mine !== this.#asked) return false;
			throw error;
		} finally {
			if (mine === this.#asked) this.searching = false;
		}
	}

	async again(): Promise<void> {
		const term = this.searched;
		if (this.matches === null || !term) return;
		const mine = ++this.#asked;
		try {
			const found = await this.#ask(term);
			if (mine === this.#asked) this.matches = found;
		} catch {}
	}
}

export const SITES_PER_PAGE = 60;

export class Sites {
	items = $state<Site[]>([]);
	loading = $state(false);
	failed = $state(false);
	failure = $state<unknown>(null);
	loaded = $state(false);

	forget(): void {
		this.items = [];
		this.total = 0;
		this.loaded = false;
	}

	total = $state(0);

	#reads = new Reads();

	sort = $state<EntitySort>('largest');

	narrowing = $state<Record<string, string[]>>({});

	at = $state(0);

	async fill(
		paging: CardPaging,
		sort: EntitySort = this.sort,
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
				api.get<components['schemas']['SiteList']>('/sites', {
					query: { ...narrowing, prefix, anywhere: 'true', sort, ...asked(ask) }
				}),
			(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset }),
			reading
		);
	}

	async load(
		sort: EntitySort = this.sort,
		offset = 0,
		limit = SITES_PER_PAGE,
		narrowing: Record<string, string[]> = this.narrowing,
		prefix = '',
		from: string | null = null
	): Promise<void> {
		const reading = this.#reads.begin();
		this.sort = sort;
		this.narrowing = narrowing;
		this.loading = true;
		this.failed = false;
		try {
			await reading.settle(
				() =>
					api.get<components['schemas']['SiteList']>('/sites', {
						query: { ...narrowing, sort, limit, prefix, ...(from === null ? { offset } : { from }) }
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

	async choices(prefix = '', limit = PICK_PAGE): Promise<{ items: Site[]; total: number }> {
		const page = await api.get<components['schemas']['SiteList']>('/sites', {
			query: { prefix, limit, offset: 0, sort: 'name_az' }
		});
		const named = page.items.filter((one) => !one.locked);
		return { items: named, total: page.total - (page.items.length - named.length) };
	}

	async create(
		name: string,
		details?: { notes: string | null; aliases: string[]; parent: string | null; links: string[] }
	): Promise<Site> {
		const created = await api.post<Site>('/sites', { body: { name, ...(details ?? {}) } });
		this.#reads.wrote();
		const held = this.items.length;
		this.items = [...this.items.filter((p) => p.id !== created.id), created].sort(byName);
		if (this.items.length > held) this.total += 1;
		return created;
	}

	async save(
		id: string,
		name: string,
		record?: {
			notes: string | null;
			aliases: string[];
			parent: string | null;
			links: string[];
		}
	): Promise<Site> {
		const updated = await api.put<Site>(`/sites/${id}`, { body: { name, ...record } });
		this.#reads.wrote();
		const existing = this.items.find((one) => one.id === id);
		const merged = {
			...updated,
			asset_count: existing?.asset_count ?? updated.asset_count,
			people_count: existing?.people_count ?? updated.people_count
		};
		this.items = this.items.map((p) => (p.id === id ? merged : p)).sort(byName);
		return merged;
	}

	async setFavorite(id: string, favorite: boolean): Promise<void> {
		await this.#state(id, `/sites/${id}/favorite`, { favorite });
	}

	async setRating(id: string, rating: number | null): Promise<void> {
		await this.#state(id, `/sites/${id}/rating`, { rating });
	}

	async setDetails(
		id: string,
		notes: string | null,
		record?: { aliases: string[]; parent: string | null; links?: string[] }
	): Promise<void> {
		const body: Record<string, unknown> = { notes };
		if (record) {
			body.aliases = record.aliases;
			body.parent = record.parent;
			if (record.links) body.links = record.links;
		}
		await api.put<void>(`/sites/${id}/details`, { body });
		this.#apply(id, { notes });
	}

	async setCover(
		id: string,
		assetId: string | null,
		atMs: number | null = null,
		more?: CoverMore
	): Promise<Site> {
		const updated = await api.put<Site>(`/sites/${id}/cover`, {
			body: coverBody(assetId, atMs, more)
		});
		this.#apply(id, coverOf(updated));
		return updated;
	}

	async uploadCover(id: string, file: File): Promise<Site> {
		const form = new FormData();
		form.set('file', file);
		const updated = await api.post<Site>(`/sites/${id}/cover-picture`, { body: form });
		this.#apply(id, coverOf(updated));
		return updated;
	}

	async #state(id: string, path: ApiPath, body: Record<string, unknown>): Promise<void> {
		const before = held(this.byId(id), Object.keys(body));
		this.#apply(id, body);
		try {
			this.#apply(id, await api.put<components['schemas']['EntityStateView']>(path, { body }));
		} catch (error) {
			this.#apply(id, before);
			throw error;
		}
	}

	#apply(id: string, patch: Record<string, unknown>): void {
		this.#reads.wrote();
		this.items = this.items.map((one) => (one.id === id ? { ...one, ...patch } : one));
	}

	async remove(id: string): Promise<void> {
		await api.del<void>(`/sites/${id}`);
		this.#reads.wrote();
		const held = this.items.length;
		this.items = this.items.filter((p) => p.id !== id);
		if (this.items.length < held) this.total = Math.max(0, this.total - 1);
	}

	async setVault(id: string, vault: boolean): Promise<void> {
		await api.put<void>(`/sites/${id}/vault`, { body: { vault } });
		await this.load();
	}

	async one(id: string): Promise<Site> {
		return api.get<Site>(`/sites/${id}`);
	}

	async several(ids: string[]): Promise<Site[]> {
		return Promise.all(ids.map((id) => this.one(id)));
	}

	byId(id: string): Site | undefined {
		return this.items.find((p) => p.id === id);
	}
}

export const people = new People();
export const sites = new Sites();

function bySeenThenName(a: Person, b: Person): number {
	if (a.asset_count !== b.asset_count) return b.asset_count - a.asset_count;
	return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
}

function byName(a: Site, b: Site): number {
	return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
}
