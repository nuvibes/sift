/**
 * What one file belongs to, as the band under its picture draws it: who is in it, which Sites it
 * is filed under, the collections, photo sets and song holding it, and its tags. Each list is its
 * own request and its own failure, since the picture is the point; each removal moves the chip at
 * once and puts it back with a sentence if the server refuses.
 */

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

/** Enough of a person to draw them as a face, name them and link to their page. */
type PersonRef = Pick<components['schemas']['PersonView'], 'id' | 'name'> &
	Partial<Pick<components['schemas']['PersonView'], 'source' | 'source_name' | 'named_faces'>> &
	CoverOf;

/** A collection, photo set or song holding the file, with the fields that name its cover. */
export type Membership = { kind: 'collection' | 'photo_set' | 'song' } & Pick<
	components['schemas']['CollectionSummary'],
	'id' | 'name'
> &
	CoverOf;

/** A tag as a chip draws it: an id and a name. */
type TagRef = Pick<components['schemas']['TagView'], 'id' | 'name'>;

/** The id, the name and the fields that name the cover, off a listing row of any kind. */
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

/* Asked with `?asset=` on the three lists, the leaf the walls filter by. */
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

/** The longest the panel waits for a picture before it reads anyway: a clip held paused never plays. */
export const PANEL_WAIT_MS = 1000;

/* The stores' writes answer a refusal, never throw it. Whether the file came off, said if not. */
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
	/* Which Sites the file is filed under: a file reaches a Site through an account, so its own list. */
	filings = $state<Filing[]>([]);
	partOf = $state<Membership[]>([]);
	tags = $state<TagRef[]>([]);
	/* Which file the lists were last read for, so "nothing here" waits for their answers. */
	bandFor = $state<string | null>(null);
	/** Which file the view is about now, which an answer must still be about. */
	private current: () => string;
	/* A removal on the band, so a read begun before it does not put the row back. */
	#changes = new OwnChanges();

	constructor(current: () => string) {
		this.current = current;
	}

	readonly heldBy = $derived(this.partOf.filter((one) => one.kind === 'collection'));
	readonly shotIn = $derived(this.partOf.filter((one) => one.kind === 'photo_set'));
	/* The song the file carries: one at most. */
	readonly setTo = $derived(this.partOf.filter((one) => one.kind === 'song'));

	/* The one Site a song's name could have come from, or none where two could have. */
	readonly onlySite = $derived.by(() => {
		const names = new Set(
			this.filings.flatMap((one) => (one.site_id && one.site ? [one.site] : []))
		);
		return names.size === 1 ? ([...names][0] ?? null) : null;
	});

	/** A new file: nothing the last one belonged to may sit under the new picture. */
	clear(): void {
		// A removal still being written is the last file's, and must not drop this one's lists.
		this.#changes = new OwnChanges();
		this.people = [];
		this.filings = [];
		this.partOf = [];
		this.tags = [];
		this.bandFor = null;
	}

	/*
	 * The file the panel under the picture is about. It follows the file on screen once that file's
	 * picture is up (`pictured`), or after `PANEL_WAIT_MS`, so the panel's dozen requests never
	 * queue in front of the stream.
	 */
	settled = $state('');
	#waiting: ReturnType<typeof setTimeout> | undefined;
	#then: (() => void) | undefined;

	/** The view was pointed at a file: the band reads it once its picture is up, then `then`. */
	step(then?: () => void): void {
		clearTimeout(this.#waiting);
		this.#then = then;
		// The same file read again (a refresh, a rename) has no picture to wait for.
		if (this.settled === this.current()) return this.pictured(true);
		this.clear();
		this.#waiting = setTimeout(() => this.pictured(), PANEL_WAIT_MS);
	}

	/** The picture is up: the panel follows it, and the band is read. */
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

	/** The view is going: nothing waits on it. */
	stop(): void {
		clearTimeout(this.#waiting);
	}

	/** Read the lists for this file all together, each drawn as it lands. */
	async load(wanted: string): Promise<void> {
		/* A re-read that found nothing new writes nothing, so no chip is drawn twice. */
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
				.catch(() => {
					// Kept as drawn: no row, on a first read.
				}),
			filingsOf(wanted)
				.then((under) => {
					if (here() && moved(this.filings, under)) this.filings = under;
				})
				.catch(() => {
					// Kept as drawn, which on a first read is a file filed under nothing.
				}),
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

	/* One row off a list on the press, and back in its place if the server refuses while the same
	   file is still shown. */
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

	/** Take this file out of a collection, a photo set or a song, as the entity's page does. */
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

	/* No confirm: nothing is deleted or moved, and the way back is one drop onto the Site's card. */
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

	/* Take somebody off this file, and the name off every face in it; admin only. */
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
		// Said once the list has settled, so the Undo's own read draws the chip in its place.
		if (answer.done) saidOff(person, answer.done, () => void this.load(from));
	}
}
