/* LIVE: followed by lib/components/AssetView.svelte (the band read again on the library and jobs bells: followSoon) */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import type { CoverOf } from '$lib/components/EntityPreview.svelte';
import { songs } from '$lib/entity/songs.svelte';
import { tags as tagStore } from '$lib/entity/tags.svelte';
import { collections } from '$lib/library/collections.svelte';
import { filingsOf, removeFiling, type Filing } from '$lib/library/filings';
import { announceSkipped, type BulkWriteDone } from '$lib/library/bulk';
import { OwnChanges } from '$lib/library/changes.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { saidOff } from '$lib/people/off-files';
import { people as peopleStore, type PeopleAssigned } from '$lib/people/people.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

type PersonRef = Pick<components['schemas']['PersonView'], 'id' | 'name'> &
	Partial<Pick<components['schemas']['PersonView'], 'source' | 'source_name' | 'named_faces'>> &
	CoverOf;

export type Membership = { kind: 'collection' | 'photo_set' | 'song' } & Pick<
	components['schemas']['CollectionSummary'],
	'id' | 'name'
> &
	CoverOf;

type TagRef = Pick<components['schemas']['TagView'], 'id' | 'name'>;

function coverOf(
	one: Pick<components['schemas']['CollectionSummary'], 'id' | 'name'> & CoverOf
): Omit<Membership, 'kind'> {
	return {
		id: one.id,
		name: one.name,
		cover_asset_id: one.cover_asset_id,
		cover_upload_id: one.cover_upload_id,
		cover_at_ms: one.cover_at_ms,
		art: one.art
	};
}

async function membershipsOf(assetId: string): Promise<Membership[]> {
	const [held, shot, sung] = await Promise.all([
		api.get<components['schemas']['CollectionList']>('/collections', {
			query: { asset: assetId, limit: 50 }
		}),
		api.get<components['schemas']['PhotoSetList']>('/photo-sets', {
			query: { asset: assetId, limit: 50 }
		}),
		api.get<components['schemas']['SongList']>('/songs', {
			query: { asset: assetId, limit: 1 }
		})
	]);
	return [
		...held.items.map((one) => ({ kind: 'collection' as const, ...coverOf(one) })),
		...shot.items.map((one) => ({ kind: 'photo_set' as const, ...coverOf(one) })),
		...sung.items.map((one) => ({ kind: 'song' as const, ...coverOf(one) }))
	];
}

export const PANEL_WAIT_MS = 1000;

async function wentOff(write: Promise<BulkWriteDone>): Promise<boolean> {
	const done = await write;
	if (!(done.skipped > 0)) return true;
	announceSkipped(done);
	return false;
}

function moved(held: unknown, read: unknown): boolean {
	return JSON.stringify(held) !== JSON.stringify(read);
}

export class FileBand {
	people = $state<PersonRef[]>([]);
	filings = $state<Filing[]>([]);
	partOf = $state<Membership[]>([]);
	tags = $state<TagRef[]>([]);
	bandFor = $state<string | null>(null);
	private current: () => string;
	#changes = new OwnChanges();

	constructor(current: () => string) {
		this.current = current;
	}

	readonly heldBy = $derived(this.partOf.filter((one) => one.kind === 'collection'));
	readonly shotIn = $derived(this.partOf.filter((one) => one.kind === 'photo_set'));
	readonly setTo = $derived(this.partOf.filter((one) => one.kind === 'song'));

	readonly onlySite = $derived.by(() => {
		const names = new Set(
			this.filings.flatMap((one) => (one.site_id && one.site ? [one.site] : []))
		);
		return names.size === 1 ? ([...names][0] ?? null) : null;
	});

	clear(): void {
		this.#changes = new OwnChanges();
		this.people = [];
		this.filings = [];
		this.partOf = [];
		this.tags = [];
		this.bandFor = null;
	}

	settled = $state('');
	#waiting: ReturnType<typeof setTimeout> | undefined;
	#then: (() => void) | undefined;

	step(then?: () => void): void {
		clearTimeout(this.#waiting);
		this.#then = then;
		if (this.settled === this.current()) return this.pictured(true);
		this.clear();
		this.#waiting = setTimeout(() => this.pictured(), PANEL_WAIT_MS);
	}

	pictured(again = false): void {
		clearTimeout(this.#waiting);
		const now = this.current();
		if (this.settled === now && !again) return;
		this.settled = now;
		void this.load(now);
		const then = this.#then;
		this.#then = undefined;
		then?.();
	}

	stop(): void {
		clearTimeout(this.#waiting);
	}

	async load(wanted: string): Promise<void> {
		const changes = this.#changes;
		const mark = changes.mark();
		const here = () =>
			wanted === this.current() && changes === this.#changes && changes.since(mark);
		await Promise.all([
			api
				.get<PersonRef[]>(`/assets/${wanted}/people`)
				.then((inIt) => {
					if (here() && moved(this.people, inIt)) this.people = inIt;
				})
				.catch(() => {}),
			filingsOf(wanted)
				.then((under) => {
					if (here() && moved(this.filings, under)) this.filings = under;
				})
				.catch(() => {}),
			membershipsOf(wanted)
				.catch(() => [])
				.then((held) => {
					if (here() && moved(this.partOf, held)) this.partOf = held;
				}),
			api
				.get<TagRef[]>(`/assets/${wanted}/tags`)
				.catch(() => [])
				.then((put) => {
					if (here() && moved(this.tags, put)) this.tags = put;
				})
		]);
		if (here()) this.bandFor = wanted;
	}

	async #takeOff<T>(
		rows: () => T[],
		draw: (next: T[]) => void,
		isIt: (one: T) => boolean,
		write: (id: string) => Promise<boolean>
	): Promise<void> {
		const id = this.current();
		const at = rows().findIndex(isIt);
		const row = rows()[at];
		await this.#changes.change(async () => {
			draw(rows().filter((one) => !isIt(one)));
			if ((await write(id)) || id !== this.current()) return;
			if (row === undefined || rows().some(isIt)) return;
			draw([...rows().slice(0, at), row, ...rows().slice(at)]);
		});
	}

	async leave(one: Membership): Promise<void> {
		await this.#takeOff(
			() => this.partOf,
			(next) => (this.partOf = next),
			(each) => each.kind === one.kind && each.id === one.id,
			(id) => {
				if (one.kind === 'collection') return wentOff(collections.removeItems(one.id, [id]));
				if (one.kind === 'song') return wentOff(songs.remove(one.id, [id]));
				return wentOff(photoSets.remove(one.id, [id]));
			}
		);
	}

	async untag(tagId: string): Promise<void> {
		await this.#takeOff(
			() => this.tags,
			(next) => (this.tags = next),
			(one) => one.id === tagId,
			(id) => wentOff(tagStore.assign([id], [tagId], false))
		);
	}

	async unfile(usernameId: string): Promise<void> {
		await this.#takeOff(
			() => this.filings,
			(next) => (this.filings = next),
			(filing) => filing.username_id === usernameId,
			async (id) => {
				try {
					await removeFiling(id, usernameId);
					return true;
				} catch (error) {
					toasts.show("Sift couldn't remove the username from this file", {
						tone: 'error',
						failure: error
					});
					return false;
				}
			}
		);
	}

	async detach(person: Pick<PersonRef, 'id' | 'name'>): Promise<void> {
		const from = this.current();
		const answer: { done?: PeopleAssigned } = {};
		await this.#takeOff(
			() => this.people,
			(next) => (this.people = next),
			(one) => one.id === person.id,
			async (id) => {
				answer.done = await peopleStore.assign([id], [person.id], false);
				return !(answer.done.skipped > 0);
			}
		);
		if (answer.done) saidOff(person, answer.done, () => void this.load(from));
	}
}
