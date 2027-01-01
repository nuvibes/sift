import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

/* LIVE: followed by routes/people/[id]/+page.svelte (UsernamesByCard.read on the library bell; the Site page the same) */

export type Username = components['schemas']['UsernameView'];

type UsernamePage = components['schemas']['UsernamePageView'];

interface UsernameQuery {
	q?: string;
	siteId?: string;
	personId?: string;
	unattached?: boolean;
	limit?: number;
	offset?: number;
	from?: string;
	near?: number | null;
	sort?: string;
}

function params(query: UsernameQuery): Record<string, string> {
	const sent: Record<string, string> = {};
	if (query.q) sent.q = query.q;
	if (query.siteId) sent.site_id = query.siteId;
	if (query.personId) sent.person_id = query.personId;
	if (query.unattached !== undefined) sent.unattached = String(query.unattached);
	if (query.limit !== undefined) sent.limit = String(query.limit);
	if (query.offset !== undefined) sent.offset = String(query.offset);
	if (query.from !== undefined) sent.from = query.from;
	if (query.from !== undefined && query.near !== undefined && query.near !== null)
		sent.near = String(query.near);
	if (query.sort) sent.sort = query.sort;
	return sent;
}

const EVERY_PAGE = 200;

export function holdsSomething(one: Username): boolean {
	return one.asset_count > 0 || Boolean(one.number);
}

export function usernamesBy(
	all: readonly Username[],
	key: 'site_id' | 'person_id'
): Map<string, Username[]> {
	const filed = new Map<string, Username[]>();
	for (const one of all) {
		const at = one[key];
		if (!at || !holdsSomething(one) || !one.username.trim()) continue;
		const list = filed.get(at);
		if (list) list.push(one);
		else filed.set(at, [one]);
	}
	return filed;
}

class Usernames {
	async list(query: UsernameQuery = {}): Promise<UsernamePage> {
		return await api.get<UsernamePage>('/usernames', { query: params(query) });
	}

	async save(
		id: string,
		changes: Partial<Pick<Username, 'display_name' | 'url' | 'number'>> & {
			replaceNumber?: boolean;
		}
	): Promise<Username> {
		const { replaceNumber, ...body } = changes;
		return await api.put<Username>(`/usernames/${id}`, {
			body: replaceNumber ? { ...body, replace_number: true } : body
		});
	}

	async attach(
		id: string,
		who: { personId: string; asAlias?: boolean } | { newPersonName: string; asAlias?: boolean }
	): Promise<Username> {
		const body =
			'personId' in who
				? { person_id: who.personId, as_alias: who.asAlias ?? true }
				: { new_person_name: who.newPersonName, as_alias: who.asAlias ?? true };
		return await api.post<Username>(`/usernames/${id}/person`, { body });
	}

	async detach(id: string): Promise<void> {
		await api.del(`/usernames/${id}/person`);
	}

	async allOf(query: Pick<UsernameQuery, 'personId' | 'siteId'>): Promise<Username[]> {
		const held: Username[] = [];
		for (;;) {
			const page = await this.list({ ...query, limit: EVERY_PAGE, offset: held.length });
			held.push(...page.items);
			if (page.items.length === 0 || held.length >= page.total) return held;
		}
	}
}

export const usernames = new Usernames();

export class UsernamesByCard {
	#filed = $state<Map<string, Username[]>>(new Map());
	#asked = 0;
	readonly #key: 'site_id' | 'person_id';

	constructor(key: 'site_id' | 'person_id') {
		this.#key = key;
	}

	of(cardId: string): Username[] {
		return this.#filed.get(cardId) ?? [];
	}

	async read(query: Pick<UsernameQuery, 'personId' | 'siteId'>): Promise<void> {
		const wanted = ++this.#asked;
		try {
			const all = await usernames.allOf(query);
			if (wanted === this.#asked) this.#filed = usernamesBy(all, this.#key);
		} catch {
			if (wanted === this.#asked) this.#filed = new Map();
		}
	}
}
