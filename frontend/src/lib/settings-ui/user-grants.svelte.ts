// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * What one User has been granted, as Settings > User Management shows it: the kinds with their
 * counts, then each kind's things a page at a time, read only when its row is opened.
 */
/* LIVE: followed by lib/settings-ui/UserGrants.svelte (the summary and the open kind, on the library bell) */
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { pageOf } from '$lib/entity/related.svelte';
import type { ShareableType } from '$lib/library/sharing';

export type Granted = components['schemas']['GrantedReport'];
export type GrantedThing = components['schemas']['GrantedThingResponse'];
export type GrantEffect = components['schemas']['Effect'];

/** How many things one page of a kind holds. */
const GRANTED_PAGE = 50;

/** Each kind a grant can be on, in the order the page lists them, by its words on screen. */
export const GRANTED_KINDS: readonly {
	kind: ShareableType;
	one: string;
	many: string;
}[] = [
	{ kind: 'root', one: 'library folder', many: 'Library folders' },
	{ kind: 'folder', one: 'folder', many: 'Folders' },
	{ kind: 'person', one: 'Person', many: 'People' },
	{ kind: 'tag', one: 'Tag', many: 'Tags' },
	{ kind: 'collection', one: 'Collection', many: 'Collections' },
	{ kind: 'site', one: 'Site', many: 'Sites' },
	{ kind: 'photo_set', one: 'Photo Set', many: 'Photo Sets' },
	{ kind: 'song', one: 'Song', many: 'Songs' },
	{ kind: 'item', one: 'single file', many: 'Single files' }
];

export function readGranted(user: string): Promise<Granted> {
	return api.get<Granted>('/sharing/granted', { query: { user } });
}

/** What a group's thing is called: its name, or its kind for one gone or in a locked Hidden. */
export function groupThingName(thing: { kind: ShareableType; name: string | null }): string {
	if (thing.kind === 'global') return 'The whole library';
	if (thing.name) return thing.name;
	const kind = GRANTED_KINDS.find((one) => one.kind === thing.kind);
	return `A ${kind?.one ?? 'thing'}`;
}

/** Where a thing opens: its own page, a folder's place in Browse, a file's page. */
export function grantedHref(
	kind: ShareableType,
	thing: { id: string | null; place: string | null }
): string | null {
	if (thing.id === null) return null;
	if (kind === 'root' || kind === 'folder') {
		return thing.place ? `/browse?in=${encodeURIComponent(thing.place)}` : null;
	}
	if (kind === 'item') return `/asset/${thing.id}`;
	if (kind === 'tag') return pageOf('tag', thing.id);
	if (kind === 'person') return pageOf('person', thing.id);
	if (kind === 'collection') return pageOf('collection', thing.id);
	if (kind === 'site') return pageOf('site', thing.id);
	if (kind === 'photo_set') return pageOf('photo_set', thing.id);
	if (kind === 'song') return pageOf('song', thing.id);
	return null;
}

/** Where the last page of this many begins. */
function lastPage(total: number): number {
	return Math.max(0, Math.ceil(total / GRANTED_PAGE) - 1) * GRANTED_PAGE;
}

/** One kind's things for one User and one effect, a page at a time, from the first press. */
export class GrantedList {
	things = $state<GrantedThing[]>([]);
	at = $state(0);
	loaded = $state(false);
	failed = $state(false);
	/** What was caught, for the problem line. */
	failure = $state<unknown>(null);

	readonly #user: string;
	readonly #kind: ShareableType;
	readonly #effect: GrantEffect;
	readonly #total: () => number;
	readonly #noun: [string, string];

	constructor(
		user: string,
		kind: ShareableType,
		effect: GrantEffect,
		total: () => number,
		noun: [string, string]
	) {
		this.#user = user;
		this.#kind = kind;
		this.#effect = effect;
		this.#total = total;
		this.#noun = noun;
	}

	get paged(): boolean {
		return this.#total() > GRANTED_PAGE;
	}

	/** The numbered pager under the list: each move asks the server for that page. */
	get pager(): PagerProps {
		const total = this.#total();
		return {
			offset: this.at,
			shown: this.things.length,
			total,
			noun: this.#noun[1],
			one: this.#noun[0],
			perPage: GRANTED_PAGE,
			onfirst: () => void this.read(0),
			onprevious: () => void this.read(Math.max(0, this.at - GRANTED_PAGE)),
			onnext: () => void this.read(Math.min(this.at + GRANTED_PAGE, lastPage(total))),
			onlast: () => void this.read(lastPage(total)),
			onjump: (position: number) =>
				void this.read(Math.floor(Math.max(0, position - 1) / GRANTED_PAGE) * GRANTED_PAGE)
		};
	}

	async read(at: number = this.at): Promise<void> {
		try {
			const page = await api.get<components['schemas']['GrantedThings']>(
				'/sharing/granted/things',
				{
					query: {
						user: this.#user,
						kind: this.#kind,
						effect: this.#effect,
						offset: at,
						limit: GRANTED_PAGE
					}
				}
			);
			this.things = page.items;
			this.at = at;
			this.loaded = true;
			this.failed = false;
		} catch (error) {
			[this.failed, this.failure] = [true, error];
		}
	}
}
