import { counted, filesSaid, picturesSaid } from '$lib/entity/entity-counts';
import { goto } from '$app/navigation';
import { api, ApiError } from '$lib/api/client';
import { thing } from '$lib/components/common/toast-pieces';
import { lettingGoOn, type ChoicePicture, type VerbPick } from '$lib/components/common/verbs';
import { enrichMany, type EnrichSubject } from '$lib/entity/enrich-many.svelte';
import { EntityEnrichment, sayKeptLocal, setKeptLocal } from '$lib/entity/enrichment.svelte';
import { tagPickerFor, type EntityKind as TagWall } from '$lib/entity/entity-tags.svelte';
import { setHidden } from '$lib/library/hiding';
import { allPinned, pinAll } from '$lib/library/pinning.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import type { MergeableKind } from '$lib/entity/merge.svelte';
import { pageOf, type EntityKind } from '$lib/entity/related.svelte';
import type { ShareTarget, ShareableType } from '$lib/library/sharing';
import { tags as tagStore } from '$lib/entity/tags.svelte';
import { collections } from '$lib/library/collections.svelte';
import { people, sites } from '$lib/people/people.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { vault } from '$lib/shell/vault.svelte';
import { addedToFilter, type FilterField } from '$lib/search/add-to-filter';
import { filesWallSearch } from '$lib/shell/navigation.svelte';
import { setKeptFromSwaps } from '$lib/components/swap/swap';
import { SwapStanding } from '$lib/components/swap/kept-out.svelte';
import { swapAsk } from '$lib/swap/ask.svelte';
import type { EntityVerbHandlers } from './verbs';

const FILTERED_AS: Partial<Record<EntityKind, FilterField>> = {
	person: 'people',
	tag: 'tags',
	site: 'sites',
	collection: 'collections'
};

const SWAPPED_AS: Partial<Record<EntityKind, EnrichSubject>> = {
	person: 'person',
	site: 'site',
	tag: 'tag'
};

type WallWord = 'people' | 'sites' | 'tags' | 'collections' | 'photo-sets' | 'songs';

export interface WallRow {
	id: string;
	name: string;
	count?: number;
	favorite?: boolean;
	picture?: ChoicePicture;
	hidden?: boolean;
	rating?: number | null;
	pinned?: boolean;
}

interface KindFacts {
	wall: WallWord;
	one: string;
	many: string;
	tagWall: TagWall | null;
	opinions: boolean;
	enrichAs: EnrichSubject | null;
	mergeable: MergeableKind | null;
	consequence: (rows: WallRow[]) => string;
	reach: ShareableType | null;
	nameLimit: number;
}

function amount(row: WallRow, whole: string): string {
	return row.count === undefined ? whole : filesSaid(row.count);
}

function each(
	rows: WallRow[],
	said: (named: string, count: number) => string,
	rest = ''
): string | null {
	const phrases: string[] = [];
	for (const { name, count } of rows.slice(0, 3)) {
		if (count === undefined) return null;
		phrases.push(said(name ? `"${name}"` : 'one in Hidden', count));
	}
	const more = rows.length - phrases.length;
	const last = more > 0 ? `${counted(more)} more${rest}` : phrases.pop();
	return `${phrases.join(', ')} and ${last}`;
}

function offEach(rows: WallRow[], whole: string): string {
	const from = (named: string, count: number) => `${named} from ${filesSaid(count)}`;
	return `This removes ${each(rows, from, ' from their files') ?? whole}.`;
}

export const KIND_FACTS: Record<EntityKind, KindFacts> = {
	person: {
		wall: 'people',
		one: 'Person',
		many: 'People',
		tagWall: 'people',
		opinions: true,
		enrichAs: 'person',
		mergeable: 'person',
		reach: 'person',
		nameLimit: 120,
		consequence: (rows) =>
			rows.length === 1
				? `This removes the Person from ${amount(rows[0], 'every file they are on')}, and deletes their aliases and sharing settings. It doesn't delete the files.`
				: `${offEach(rows, 'these People from every file they are on')} This also deletes their aliases and sharing settings. It doesn't delete the files.`
	},
	site: {
		wall: 'sites',
		one: 'Site',
		many: 'Sites',
		tagWall: 'sites',
		opinions: true,
		enrichAs: 'site',
		mergeable: 'site',
		reach: 'site',
		nameLimit: 120,
		consequence: (rows) =>
			rows.length === 1
				? `This removes the Site from ${amount(rows[0], 'all of its files')}, and deletes its sharing settings. It doesn't delete the files or People.`
				: `${offEach(rows, 'these Sites from all of their files')} This also deletes their sharing settings. It doesn't delete the files or People.`
	},
	tag: {
		wall: 'tags',
		one: 'Tag',
		many: 'Tags',
		tagWall: null,
		opinions: true,
		enrichAs: 'tag',
		mergeable: null,
		reach: 'tag',
		nameLimit: 64,
		consequence: (rows) =>
			rows.length === 1
				? `This removes the Tag from ${amount(rows[0], 'every file with it')}, and deletes its sharing settings. It doesn't delete the files.`
				: `${offEach(rows, 'these Tags from every file with them')} This also deletes their sharing settings. It doesn't delete the files.`
	},
	collection: {
		wall: 'collections',
		one: 'Collection',
		many: 'Collections',
		tagWall: 'collections',
		opinions: true,
		enrichAs: null,
		mergeable: null,
		reach: 'collection',
		nameLimit: 120,
		consequence: (rows) =>
			rows.length === 1
				? `This deletes the Collection and its sharing settings. It doesn't delete or move ${amount(rows[0], 'everything in it')}.`
				: `This deletes ${each(rows, (named, count) => `${named} (${filesSaid(count)})`) ?? 'these Collections'} and their sharing settings. It doesn't delete or move the files.`
	},
	photo_set: {
		wall: 'photo-sets',
		one: 'Photo Set',
		many: 'Photo Sets',
		tagWall: 'photo-sets',
		opinions: true,
		enrichAs: null,
		mergeable: null,
		reach: 'photo_set',
		nameLimit: 120,
		consequence: (rows) => {
			const pictures = (named: string, held: number) => `${named} (${picturesSaid(held)})`;
			if (rows.length > 1)
				return `This only deletes ${each(rows, pictures) ?? 'these Photo Sets'}, not their photos. You can't undo this.`;
			const count = rows[0].count;
			const stay =
				count === undefined
					? 'photos in it stay in the same location'
					: count === 1
						? '1 photo stays in the same location'
						: `${counted(count)} photos stay in the same location`;
			return `The ${stay} on your disk. This only deletes the Photo Set, and you can't undo it.`;
		}
	},
	song: {
		wall: 'songs',
		one: 'Song',
		many: 'Songs',
		tagWall: null,
		opinions: true,
		enrichAs: null,
		mergeable: 'song',
		reach: 'song',
		nameLimit: 200,
		consequence: (rows) =>
			rows.length === 1
				? `This removes the Song from ${amount(rows[0], 'every file with it')}. It doesn't delete the files.`
				: `${offEach(rows, 'these Songs from their files')} It doesn't delete the files.`
	}
};

export function renameRefusal(one: string, wanted: string, error: unknown): string {
	return error instanceof ApiError && error.status === 409
		? `You already have a ${one} called "${wanted}"`
		: "Sift couldn't save that name";
}

async function writeName(
	kind: EntityKind,
	wall: WallWord,
	id: string,
	name: string
): Promise<void> {
	if (kind === 'tag') {
		await tagStore.rename(id, name);
		return;
	}
	await api.put(`/${wall}/${id}`, { body: { name } });
}

function heldBy(kind: EntityKind): { items: { id: string; name: string }[] } | null {
	if (kind === 'person') return people;
	if (kind === 'site') return sites;
	if (kind === 'collection') return collections;
	return null;
}

function drawName(kind: EntityKind, id: string, name: string): () => void {
	const store = heldBy(kind);
	const before = store?.items.find((one) => one.id === id)?.name;
	if (!store || before === undefined) return () => {};
	const swap = (from: string, to: string) => {
		store.items = store.items.map((one) =>
			one.id === id && one.name === from ? { ...one, name: to } : one
		);
	};
	swap(before, name);
	return () => swap(name, before);
}

interface WallAround {
	kind: () => EntityKind;
	rows: () => WallRow[];
	changed: () => void;
	clear: () => void;
	pins?: boolean;
}

export class WallVerbs {
	#around: WallAround;

	renaming = $state<WallRow | null>(null);
	renameOpen = $state(false);
	renameTo = $state('');

	sharing = $state<ShareTarget[]>([]);
	shareOpen = $state(false);

	confirming = $state<WallRow[]>([]);
	confirmOpen = $state(false);

	merging = $state<WallRow[]>([]);
	mergeOpen = $state(false);

	hiddenAbout = $state<ShareTarget | null>(null);
	hiddenOpen = $state(false);

	constructor(around: WallAround) {
		this.#around = around;
	}

	changed(): void {
		this.#around.changed();
	}

	get facts(): KindFacts {
		return KIND_FACTS[this.#around.kind()];
	}

	get kind(): EntityKind {
		return this.#around.kind();
	}

	rowsFor(ids: string[]): WallRow[] {
		const held = this.#around.rows();
		return ids
			.map((id) => held.find((row) => row.id === id))
			.filter((row): row is WallRow => row !== undefined);
	}

	targetsOf(ids: string[]): ShareTarget[] {
		const type = this.facts.reach;
		if (!type) return [];
		return this.rowsFor(ids).map((row) => ({ type, id: row.id, label: row.name }));
	}

	allHidden(ids: string[]): boolean {
		const rows = this.rowsFor(ids);
		return rows.length > 0 && rows.length === ids.length && rows.every((row) => row.hidden);
	}

	sharedRating(ids: string[]): number | null {
		const rows = this.rowsFor(ids);
		if (rows.length === 0) return null;
		const first = rows[0].rating ?? null;
		return rows.every((row) => (row.rating ?? null) === first) ? first : null;
	}

	allPinned(ids: string[]): boolean {
		const rows = this.rowsFor(ids);
		return rows.length === ids.length && allPinned(rows.map((row) => row.pinned));
	}

	allFavorite(ids: string[]): boolean {
		const rows = this.rowsFor(ids);
		return rows.length > 0 && rows.length === ids.length && rows.every((row) => row.favorite);
	}

	askAboutHidden(id: string): void {
		this.hiddenAbout = this.targetsOf([id])[0] ?? null;
		if (this.hiddenAbout) this.hiddenOpen = true;
	}

	applied(): void {
		this.#around.clear();
		this.#around.changed();
	}

	get tagPick(): VerbPick | null {
		const facts = this.facts;
		if (!facts.tagWall) return null;
		return {
			...tagPickerFor(facts.tagWall, facts.many, () => this.#around.changed()),
			finished: () => this.applied()
		};
	}

	get handlers(): EntityVerbHandlers {
		const facts = this.facts;
		const handlers: EntityVerbHandlers = {
			rename: (ids) => this.askToRename(ids),
			remove: (ids) => this.askToDelete(ids)
		};
		if (facts.reach) {
			handlers.share = (ids) => this.askToShare(ids);
			handlers.hide = (ids, wanted) => void this.hideAll(ids, wanted);
		}
		handlers.ask = (ids) => {
			const kind = this.#around.kind();
			const things = this.rowsFor(ids).map(({ id, name }) => ({ kind, id, name }));
			swapAsk.things(things, () => this.#around.clear());
		};
		const tagPick = this.tagPick;
		if (tagPick) handlers.tag = tagPick;
		if (facts.opinions) {
			handlers.favorite = (ids) => void this.favoriteAll(ids);
			handlers.rate = (ids, stars) => void this.rateAll(ids, stars);
		}
		const asking = facts.enrichAs;
		const letGo = () => this.#around.clear();
		if (asking) {
			const stands = this.enrichment(asking);
			handlers.enrich = (ids, box) => {
				if (stands.anyRefused(ids)) return void sayKeptLocal();
				lettingGoOn(enrichMany(asking, ids, box ?? '', this.rowsFor(ids)[0]?.name), letGo);
			};
			handlers.lookUp = (ids) => {
				if (stands.anyRefused(ids)) return void sayKeptLocal();
				void goto(`${pageOf(this.#around.kind(), ids[0])}?enrich=1`);
			};
			handlers.keepLocal = (ids, kept) => {
				const each = ids.map((id) =>
					setKeptLocal(asking, id, kept).then((state) => {
						stands.mark([id], state);
						return state !== null;
					})
				);
				lettingGoOn(
					Promise.all(each).then((went) => went.every(Boolean)),
					letGo
				);
			};
		}
		const field = FILTERED_AS[this.#around.kind()];
		if (field) {
			handlers.filter = {
				add: (ids, all) => void this.addToFilter(field, ids, all),
				several: true
			};
		}
		const swapped = SWAPPED_AS[this.#around.kind()];
		if (swapped) {
			const standing = this.swapStanding(swapped);
			handlers.keepFromSwaps = (ids, kept) => {
				let failure: unknown;
				const each = ids.map((id) =>
					setKeptFromSwaps(swapped, id, kept).then(
						(state) => {
							standing.mark(state);
							return true;
						},
						(error: unknown) => {
							failure ??= error;
							return false;
						}
					)
				);
				lettingGoOn(
					Promise.all(each).then((went) => {
						this.#saySwapping(ids, kept, went.filter((one) => !one).length, failure);
						return went.every(Boolean);
					}),
					letGo
				);
			};
		}
		if (facts.mergeable) handlers.merge = (ids) => this.askToMerge(ids);
		if (this.#around.pins) handlers.pin = (ids, wanted) => void this.pinAll(ids, wanted);
		return handlers;
	}

	#saySwapping(ids: string[], kept: boolean, refused: number, failure: unknown): void {
		const { one, many } = this.facts;
		if (refused > 0) {
			const which =
				ids.length > 1 ? ` for ${counted(refused)} of the ${counted(ids.length)} ${many}` : '';
			toasts.show(`Sift couldn't change the Swap setting${which}`, {
				tone: 'error',
				...(ids.length === 1 ? { failure } : { partFailure: failure })
			});
			return;
		}
		const name = ids.length === 1 ? this.rowsFor(ids)[0]?.name : undefined;
		const several = ids.length === 1 ? `the ${one}` : `${counted(ids.length)} ${many}`;
		const which = name ? thing(this.#around.kind(), ids[0], name) : several;
		toasts.show(
			kept ? ["You can't add ", which, ' to a Swap'] : ['You can add ', which, ' to a Swap again'],
			{ tone: 'success' }
		);
	}

	readonly #standing: Record<EnrichSubject, EntityEnrichment> = {
		person: new EntityEnrichment('person'),
		site: new EntityEnrichment('site'),
		tag: new EntityEnrichment('tag')
	};

	enrichment(subject: EnrichSubject): EntityEnrichment {
		return this.#standing[subject];
	}

	readonly #swaps: Record<EnrichSubject, SwapStanding> = {
		person: new SwapStanding('person'),
		site: new SwapStanding('site'),
		tag: new SwapStanding('tag')
	};

	swapStanding(subject: EnrichSubject): SwapStanding {
		return this.#swaps[subject];
	}

	keptFromSwaps(ids: string[]): boolean {
		const swapped = SWAPPED_AS[this.#around.kind()];
		return swapped ? this.swapStanding(swapped).allKeptOut(ids) : false;
	}

	async addToFilter(field: FilterField, ids: string[], all: boolean): Promise<void> {
		const names = this.rowsFor(ids).map((row) => row.name);
		if (names.length === 0) return;
		await goto(addedToFilter(filesWallSearch(), field, names, all));
	}

	askToRename(ids: string[]): void {
		const row = this.rowsFor(ids)[0];
		if (!row) return;
		this.renaming = row;
		this.renameTo = row.name;
		this.renameOpen = true;
	}

	async rename(): Promise<void> {
		const row = this.renaming;
		const wanted = this.renameTo.trim();
		this.renaming = null;
		if (!row || !wanted || wanted === row.name) return;
		const facts = this.facts;
		const putBack = drawName(this.#around.kind(), row.id, wanted);
		try {
			await writeName(this.#around.kind(), facts.wall, row.id, wanted);
			this.#around.changed();
		} catch (error) {
			putBack();
			toasts.show(renameRefusal(facts.one, wanted, error), { tone: 'error', failure: error });
		}
	}

	askToShare(ids: string[]): void {
		this.sharing = this.targetsOf(ids);
		if (this.sharing.length > 0) this.shareOpen = true;
	}

	askToMerge(ids: string[]): void {
		if (ids.length === 0) return;
		const held = this.rowsFor(ids);
		this.merging = ids.map((id) => held.find((row) => row.id === id) ?? { id, name: '' });
		this.mergeOpen = true;
	}

	askToDelete(ids: string[]): void {
		const rows = this.rowsFor(ids);
		if (rows.length === 0) return;
		this.confirming = rows;
		this.confirmOpen = true;
	}

	get deleteTitle(): string {
		const facts = this.facts;
		const rows = this.confirming;
		if (rows.length === 1) return `Delete "${rows[0].name}"?`;
		return `Delete ${counted(rows.length)} ${facts.many}?`;
	}

	get deleteConsequence(): string {
		return this.confirming.length === 0 ? '' : this.facts.consequence(this.confirming);
	}

	get deleteLabel(): string {
		const rows = this.confirming;
		return rows.length === 1 ? `Delete ${this.facts.one}` : `Delete ${rows.length}`;
	}

	async remove(): Promise<void> {
		const rows = this.confirming;
		const facts = this.facts;
		if (rows.length === 0) return;
		let at = rows[0];
		try {
			for (const row of rows) {
				at = row;
				await api.del(`/${facts.wall}/${row.id}`);
			}
			this.#around.clear();
		} catch (error) {
			toasts.show(
				rows.length === 1
					? `Sift couldn't delete that ${facts.one}`
					: [thing(this.#around.kind(), at.id, at.name), " couldn't be deleted, so Sift stopped"],
				{
					tone: 'error',
					...(rows.length === 1 ? { failure: error } : { partFailure: error })
				}
			);
		} finally {
			this.confirming = [];
			this.#around.changed();
		}
	}

	async hideAll(ids: string[], wanted: boolean): Promise<void> {
		if (ids.length === 0) return;
		const facts = this.facts;
		const kind = this.kind;
		const name = this.rowsFor(ids.slice(0, 1))[0]?.name;
		const moved = await setHidden(ids, wanted, {
			noun: facts.one,
			plural: facts.many,
			stays: vault.unlocked,
			named: (id) => (name ? thing(kind, id, name) : undefined),
			set: (id, flag) => api.put(`/${facts.wall}/${id}/vault`, { body: { vault: flag } })
		});
		if (moved.length > 0) libraryChanges.changed();
		this.#around.clear();
		this.#around.changed();
	}

	async favoriteAll(ids: string[]): Promise<void> {
		const rows = this.#around.rows();
		const wanted = ids.some((id) => !rows.find((row) => row.id === id)?.favorite);
		await this.#opinion(ids, 'favorite', (id) =>
			api.put(`/${this.facts.wall}/${id}/favorite`, { body: { favorite: wanted } })
		);
	}

	async rateAll(ids: string[], rating: number | null): Promise<void> {
		await this.#opinion(ids, 'rating', (id) =>
			api.put(`/${this.facts.wall}/${id}/rating`, { body: { rating } })
		);
	}

	async pinAll(ids: string[], wanted: boolean): Promise<void> {
		if (ids.length === 0) return;
		const landed = await pinAll(this.facts.wall, ids, wanted, () => {});
		if (!landed) return;
		this.#around.clear();
		this.#around.changed();
	}

	async #opinion(
		ids: string[],
		what: 'favorite' | 'rating',
		save: (id: string) => Promise<unknown>
	): Promise<void> {
		const facts = this.facts;
		for (const id of ids) {
			try {
				await save(id);
			} catch (error) {
				toasts.show(`Sift couldn't save your ${what}`, { tone: 'error', failure: error });
				return;
			}
		}
		this.#around.clear();
		this.#around.changed();
	}
}
