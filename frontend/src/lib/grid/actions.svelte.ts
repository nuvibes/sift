/*
 * The things that can be done to a file or a set, once for every screen of tiles. A screen supplies
 * how to look one up, stop showing one and record a change; the dialogs are the screen's.
 */

import { copiesSaid, counted, withCopies } from '$lib/entity/entity-counts';
import { api, ApiError } from '$lib/api/client';
import { copyText } from '$lib/shell/clipboard';
import { saveAsset, saveEach } from '$lib/capture/copy-out';
import { collections } from '$lib/library/collections.svelte';
import type { Selection } from '$lib/components/common';
import {
	thing,
	wordsOf,
	type ToastPiece,
	type ToastWords
} from '$lib/components/common/toast-pieces';
import type { Choice } from '$lib/components/common/PickDialog.svelte';
import { setHidden as applyHidden } from '$lib/library/hiding';
import { filesGone, filesLeaving, libraryChanges } from '$lib/library/changes.svelte';
import { people } from '$lib/people/people.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { songs } from '$lib/entity/songs.svelte';
import type { ShareTarget } from '$lib/library/sharing';
import { tags } from '$lib/entity/tags.svelte';
import {
	announceKept,
	announceRefusal,
	announceSkipped,
	leftNamed,
	mergeBulk,
	overChunks,
	reasonFor,
	sayable,
	type BulkWriteDone,
	type DeleteDone,
	type FileLeft
} from '$lib/library/bulk';
import type { FilesAdded } from '$lib/library/files-added';
import { accountTurn } from '$lib/shell/account-scoped';
import { toasts } from '$lib/shell/toasts.svelte';
import { vault } from '$lib/shell/vault.svelte';
import type { components } from '$lib/api/schema';
import { ratingScale } from '$lib/library/rating.svelte';
import type { OpinionPatch } from '$lib/library/changes.svelte';
import { setFilesPinned } from '$lib/library/pinning.svelte';
import { takeBack } from '$lib/library/take-back';

/** The least a row must be for the bar to act on it; `hidden` absent reads as false. */
export type Actionable = Pick<
	components['schemas']['AssetSummary'],
	'id' | 'media_type' | 'favorite' | 'rating' | 'concealed' | 'original_filename'
> &
	Partial<Pick<components['schemas']['AssetSummary'], 'hidden' | 'pinned'>>;

/** `keepSelection`: a right press on the picker keeps the flyout up for the next pick. */
export interface PutOnHow {
	keepSelection?: boolean;
}

export interface Surroundings<Item extends Actionable> {
	lookup: (id: string) => Item | undefined;
	/** Cleared by every action that finishes, except a picker write (see `PutOnHow`). */
	selection: Selection;
	/** Move this screen's copy before the server answers. */
	setState?: (
		id: string,
		state: OpinionPatch,
		keep?: (item: { favorite: boolean }) => boolean
	) => void;
	forget?: (id: string) => void;
	/** A selection off in one update, where the screen can. */
	forgetMany?: (ids: readonly string[]) => void;
	refresh?: () => void;
	/** Favorites shows favorites, so un-hearting one there takes it off. */
	stillBelongs?: (item: { favorite: boolean }) => boolean;
	showingHidden?: () => boolean;
}

export type DeleteMode = 'sift' | 'disk';

/** The most files a delete answers itself: the server's `MOST_WHILE_WAITING`. */
const MOST_NAMED = 20;

/** The most files one request carries: the server's `MOST_IN_ONE_PRESS`. */
const MOST_IN_ONE_PRESS = 20_000;

const NOTHING_DONE: DeleteDone = {
	changed: 0,
	skipped: 0,
	reason: null,
	reason_many: null,
	vault_locked: false,
	moved: 0,
	in_use: 0,
	in_use_by_sift: false,
	other_reason: null,
	other_reason_many: null,
	extra_copies: 0,
	left: [],
	job_id: null
};

function addedUp(one: DeleteDone, two: DeleteDone): DeleteDone {
	return {
		changed: one.changed + two.changed,
		skipped: one.skipped + two.skipped,
		reason: one.reason ?? two.reason,
		reason_many: one.reason_many ?? two.reason_many,
		vault_locked: one.vault_locked || two.vault_locked,
		moved: one.moved + two.moved,
		in_use: one.in_use + two.in_use,
		// True of the sum only where it is true of every part that kept a file for it.
		in_use_by_sift:
			one.in_use + two.in_use > 0 &&
			[one, two].every((part) => part.in_use === 0 || part.in_use_by_sift),
		other_reason: one.other_reason ?? two.other_reason,
		other_reason_many: one.other_reason_many ?? two.other_reason_many,
		extra_copies: (one.extra_copies ?? 0) + (two.extra_copies ?? 0),
		left: [...(one.left ?? []), ...(two.left ?? [])],
		// Each request's task is followed on its own, so the sum names none.
		job_id: null
	};
}

type DeleteProgress = components['schemas']['DeleteProgress'];

/** How often a delete handed to a task is asked how far it has got. */
export const FOLLOW_EVERY_MS = 1500;

const ENDED: readonly string[] = ['done', 'failed', 'canceled'];

/** What the toast says while the files go. */
function deletingWords(done: number, of: number, mode: DeleteMode): string {
	return mode === 'disk'
		? `Deleting ${counted(done)} of ${counted(of)} files`
		: `Removing ${counted(done)} of ${counted(of)} files from Sift`;
}

interface Followed {
	jobId: string;
	ids: string[];
	pending: Set<string>;
	progress: number;
	state: string;
	note: string | null;
	/** Once it has ended: the files it did not take, by name. */
	left: readonly FileLeft[];
}

/** Deletes of one kind followed together: one toast counts through every batch of them. */
interface DeleteRun {
	mode: DeleteMode;
	toast: number;
	followed: Followed[];
}

function followed(tasks: readonly { jobId: string; ids: string[] }[]): Followed[] {
	return tasks.map((one) => ({
		...one,
		pending: new Set(one.ids),
		progress: 0,
		state: 'queued',
		note: null,
		left: []
	}));
}

/** Where a run has got: files done, of how many. */
function reached(run: DeleteRun): { done: number; total: number } {
	const total = run.followed.reduce((sum, one) => sum + one.ids.length, 0);
	const done = Math.round(
		run.followed.reduce((sum, one) => sum + one.progress * one.ids.length, 0)
	);
	return { done, total };
}

/** What a finished run says: the server's notes, or what was stopped or put back. */
function finalWords(run: DeleteRun, back: number): ToastWords {
	const notes = run.followed.map((one) => one.note).filter((one): one is string => !!one);
	const left = run.followed.flatMap((one) => one.left);
	const canceled = run.followed.some((one) => one.state === 'canceled');
	if (notes.length) {
		const said = notes.join(' ');
		/* A note counts what stayed; stopped part-way, what stayed was only not reached. */
		if (canceled || left.length === 0) return said;
		return [
			`${said} `,
			...leftNamed(left, back, ''),
			back === 1 ? ' is back where it was.' : ' are back where they were.'
		];
	}
	if (run.followed.some((one) => one.state === 'failed'))
		return "The delete didn't finish. Open Activity to see why.";
	const { done, total } = reached(run);
	if (canceled)
		return run.mode === 'disk'
			? `Canceled after deleting ${counted(done)} of ${counted(total)} files`
			: `Canceled after removing ${counted(done)} of ${counted(total)} files from Sift`;
	const verb = run.mode === 'disk' ? 'deleted' : 'removed';
	if (back > 0)
		return sayable([
			...leftNamed(left, back, back === 1 ? 'One file' : `${counted(back)} files`),
			back === 1
				? ` wasn't ${verb} and is back where it was`
				: ` weren't ${verb} and are back where they were`
		]);
	return deletingWords(done, total, run.mode);
}

/**
 * Following a delete handed to a task, from the app rather than a screen, so it goes on across
 * pages. The files left every wall at the press; any the task did not take are read back at the end.
 */
class DeleteFollower {
	#runs = new Map<DeleteMode, DeleteRun>();

	/** A batch pressed while one of its kind is under way joins it, under the same toast. */
	follow(tasks: readonly { jobId: string; ids: string[] }[], mode: DeleteMode): void {
		const joining = this.#runs.get(mode);
		if (joining) {
			joining.followed.push(...followed(tasks));
			const { done, total } = reached(joining);
			toasts.advance(joining.toast, { value: done, max: total }, deletingWords(done, total, mode));
			return;
		}
		const run: DeleteRun = { mode, toast: 0, followed: followed(tasks) };
		const { total } = reached(run);
		run.toast = toasts.show(deletingWords(0, total, mode), {
			progress: { value: 0, max: total },
			action: { label: 'Dismiss', run: () => {} },
			close: { label: 'Cancel', run: () => void this.#cancel(run) }
		});
		this.#runs.set(mode, run);
		void this.#follow(run);
	}

	/** The x stops every task of the run; the toast stays to say where it stopped. */
	async #cancel(run: DeleteRun): Promise<void> {
		for (const one of run.followed) {
			if (ENDED.includes(one.state)) continue;
			// A task that ended meanwhile has nothing to stop, which is what was asked.
			await api.post(`/jobs/${one.jobId}/cancel`).catch(() => undefined);
		}
	}

	async #follow(run: DeleteRun) {
		const turn = accountTurn();
		for (;;) {
			await new Promise((resume) => setTimeout(resume, FOLLOW_EVERY_MS));
			// Signed out meanwhile: the task goes on, and Activity has it.
			if (turn !== accountTurn()) {
				this.#runs.delete(run.mode);
				filesLeaving.release(run.followed.flatMap((one) => one.ids));
				toasts.dismiss(run.toast);
				return;
			}
			try {
				for (const one of run.followed) await this.#ask(one);
			} catch {
				this.#end(
					run,
					"Sift lost track of the delete's progress. Open Activity to see whether the delete finished.",
					'error'
				);
				return;
			}
			if (run.followed.every((one) => ENDED.includes(one.state))) {
				const back = run.followed.reduce((sum, one) => sum + one.pending.size, 0);
				const failed = run.followed.some((one) => one.state === 'failed');
				this.#end(run, finalWords(run, back), failed || back > 0 ? 'error' : 'info');
				return;
			}
			const { done, total } = reached(run);
			toasts.advance(run.toast, { value: done, max: total }, deletingWords(done, total, run.mode));
		}
	}

	/** The files not taken come back on every wall, and the toast says so, or a new one if hidden. */
	#end(run: DeleteRun, words: ToastWords, tone: 'info' | 'error'): void {
		this.#runs.delete(run.mode);
		filesLeaving.release(run.followed.flatMap((one) => one.ids));
		libraryChanges.changed();
		if (toasts.has(run.toast)) toasts.settle(run.toast, words, tone);
		else if (tone === 'error') toasts.show(words, { tone });
	}

	/** One task's progress, and the files of it that went since the last time it was asked. */
	async #ask(one: Followed): Promise<void> {
		if (ENDED.includes(one.state)) return;
		const answer = await api.post<DeleteProgress>('/assets/delete/progress', {
			body: { job_id: one.jobId, asset_ids: [...one.pending] }
		});
		const gone = answer.gone.filter((id) => one.pending.has(id));
		for (const id of gone) one.pending.delete(id);
		// Already off at the press; said again for a wall that read the page meanwhile.
		if (gone.length) filesGone.left(gone);
		one.progress = answer.progress;
		one.state = answer.state;
		one.note = answer.note ?? null;
		one.left = answer.left ?? [];
	}
}

/** The one follower, for every screen. */
export const deletes = new DeleteFollower();

type LandedKind = 'tag' | 'collection' | 'person' | 'site' | 'photo_set' | 'song';

/** A table of WORDING per kind; `lead` follows "was" and stops before the name, a link, and
 * `already` is a press that found every file there. */
const LANDED: Record<
	LandedKind,
	{
		wall: string;
		lead: string;
		many: string;
		already: string;
	}
> = {
	tag: {
		wall: '/tags',
		lead: 'tagged',
		many: 'tagged with',
		already: 'Already tagged'
	},
	collection: {
		wall: '/collections',
		lead: 'added to the Collection',
		many: 'added to the Collections',
		already: 'Already in the Collection'
	},
	person: {
		wall: '/people',
		// A person is named bare.
		lead: 'added to',
		many: 'added to',
		already: 'Already on'
	},
	site: {
		wall: '/sites',
		lead: 'added to the Site',
		many: 'added to the Sites',
		already: 'Already filed under the Site'
	},
	photo_set: {
		wall: '/photo-sets',
		lead: 'added to the Photo Set',
		many: 'added to the Photo Sets',
		already: 'Already in the Photo Set'
	},
	/* One song a file: the sentence says where it is now. */
	song: {
		wall: '/songs',
		lead: 'added to the song',
		many: 'added to the song',
		already: 'Already on the song'
	}
};

/** The picks by name, each a link to its page: past the third a count, whose press opens the rest. */
function linksTo(
	wall: string,
	kind: LandedKind,
	chosen: readonly Choice[]
): (string | ToastPiece)[] {
	const links = chosen.map((one) => ({
		text: one.name,
		kind,
		id: one.id,
		href: `${wall}/${encodeURIComponent(one.id)}`
	}));
	if (links.length <= 3)
		return links.flatMap((link, at) =>
			at === 0 ? [link] : [at === links.length - 1 ? ' and ' : ', ', link]
		);
	const [first, second, third, ...rest] = links;
	const opened = rest.flatMap((link, at) => [
		{ text: at === rest.length - 1 ? ' and ' : ', ' },
		link
	]);
	const more = { text: `${counted(rest.length)} more`, lead: ' and ', rest: opened };
	return [first, ', ', second, ', ', third, more];
}

export class AssetActions<Item extends Actionable> {
	#around: Surroundings<Item>;

	constructor(around: Surroundings<Item>) {
		this.#around = around;
	}

	/** One file's name as this screen shows it; null for a locked tile, or one it does not hold. */
	#nameOf(id: string): string | null {
		const held = this.#around.lookup(id);
		return held && !held.concealed ? held.original_filename || null : null;
	}

	get #selection(): Selection {
		return this.#around.selection;
	}

	/**
	 * Pin to ONE target state for the whole set, in one request; a wall ordered by the pin re-reads
	 * (`refresh`), since nothing leaves it.
	 */
	async pin(ids: string[], pinned: boolean): Promise<void> {
		const before = ids.map((id) => this.#around.lookup(id));
		for (const one of before) {
			if (!one) continue;
			this.#around.setState?.(one.id, {
				favorite: one.favorite,
				rating: one.rating,
				pinned
			});
		}
		/* The write is `pinning`'s, one spelling of one address. */
		const done = await setFilesPinned(ids, pinned);
		if (done.skipped > 0) {
			// All or nothing on the screen: the reply counts what was left out, never which.
			for (const one of before) {
				if (!one) continue;
				this.#around.setState?.(one.id, {
					favorite: one.favorite,
					rating: one.rating,
					pinned: one.pinned ?? false
				});
			}
			announceSkipped(done);
			this.#around.refresh?.();
			return;
		}
		// Ordered by this, so re-read.
		this.#around.refresh?.();
		this.#done(
			done.changed,
			before,
			(one) => !!one.pinned !== pinned,
			pinned ? 'Pinned' : 'Unpinned'
		);
		this.#selection.clear();
	}

	/** One target state: any not yet a favorite makes them all favorites. */
	async favorite(ids: string[]): Promise<void> {
		const wanted = ids.some((id) => !this.#around.lookup(id)?.favorite);
		const before = ids.map((id) => this.#around.lookup(id));
		for (const one of before) {
			if (!one) continue;
			// Optimistic, WITHOUT the drop test: a removed row has nowhere to come back to.
			this.#around.setState?.(one.id, { favorite: wanted, rating: one.rating });
		}
		/* ONE request for the selection (`overChunks` splits at the server's cap). */
		const done = await overChunks(ids, (chunk) =>
			api.post<BulkWriteDone>('/assets/favorite', { body: { asset_ids: chunk, favorite: wanted } })
		);
		if (done.skipped > 0) {
			/* All or nothing on the screen, as the pin. */
			for (const one of before) {
				if (!one) continue;
				this.#around.setState?.(one.id, { favorite: one.favorite, rating: one.rating });
			}
			announceSkipped(done);
			this.#around.refresh?.();
			this.#selection.clear();
			return;
		}
		/* Settled on the value written; the drop test belongs here, where it landed. */
		for (const one of before) {
			if (!one) continue;
			this.#around.setState?.(
				one.id,
				{ favorite: wanted, rating: one.rating },
				this.#around.stillBelongs
			);
		}
		if (!this.#around.setState) this.#around.refresh?.();
		// Said only for more than one file.
		this.#done(
			done.changed,
			before,
			(one) => one.favorite !== wanted,
			wanted ? 'Favorited' : 'Unfavorited'
		);
		// The action is over, so the selection is too.
		this.#selection.clear();
	}

	/** Nothing for a single file, whose tile shows it; for a set, how many the server changed, the
	 * one by its name where this screen held a single file that was not so before. */
	#done(
		changed: number,
		before: readonly (Item | undefined)[],
		differed: (one: Item) => boolean,
		verb: string
	): void {
		if (before.length < 2 || changed === 0) return;
		const others = before.filter((one) => one === undefined || differed(one));
		const only = changed === 1 && others.length === 1 ? others[0] : undefined;
		toasts.show(sayable([`${verb} `, this.#oneOf(only ? [only.id] : [], changed)]), {
			tone: 'success'
		});
	}

	/** Whether the file leaves depends on whether the vault is open. */
	async hide(ids: string[], hide: boolean): Promise<void> {
		const leaves = hide ? !vault.unlocked : (this.#around.showingHidden?.() ?? false);
		// A wall under this file's own screen drops the tile at the press too.
		if (leaves) filesGone.left(ids);
		const moved = await applyHidden(ids, hide, {
			noun: 'file',
			named: (id) => {
				const name = this.#around.lookup(id)?.original_filename;
				return name ? thing('asset', id, name) : undefined;
			},
			set: (id, wanted) => api.put(`/assets/${id}/vault`, { body: { vault: wanted } }),
			/* The whole selection in one request. */
			setMany: (wanted, vault) =>
				api.post<BulkWriteDone>('/assets/vault', { body: { asset_ids: wanted, vault } }),
			forget: leaves ? (id) => this.#around.forget?.(id) : undefined,
			restore: () => this.#readBack(),
			stays: !leaves
		});
		if (moved.length === 0) return;
		this.#selection.clear();
		// Staying put, it still wears a new mark.
		if (!leaves) libraryChanges.changed();
		if (leaves && !this.#around.forget) this.#around.refresh?.();
	}

	/** Rows taken off at the press did not go: this screen and any wall under it read again. */
	#readBack(): void {
		this.#around.refresh?.();
		libraryChanges.changed();
	}

	shareTargets(ids: string[]): ShareTarget[] {
		return ids.map((id) => ({
			type: 'item' as const,
			id,
			label: this.#around.lookup(id)?.original_filename ?? 'This file'
		}));
	}

	/**
	 * A delete already agreed to, as ONE delete however large: a few files while the request
	 * waits, more as a task the toast counts through. The files leave the wall at the press; any
	 * refused are read back, with the reason. Not a transaction: bytes deleted cannot come back.
	 */
	/** Every tile of `wanted` off the walls in one update, and whether a wall here forgot them. */
	#takeOff(wanted: string[]): boolean {
		const { forget, forgetMany } = this.#around;
		// Held until the delete ends: a wall's re-read meanwhile still lists the files not reached.
		filesLeaving.hold(wanted);
		if (forgetMany) forgetMany(wanted);
		else if (forget) for (const id of wanted) forget(id);
		filesGone.left(wanted);
		return Boolean(forget || forgetMany);
	}

	async remove(ids: string[], mode: DeleteMode): Promise<void> {
		if (ids.length === 0) return;
		const wanted = [...new Set(ids)];
		const tasks: { jobId: string; ids: string[] }[] = [];
		/* Read before the tiles go; a longer selection is a task, which counts. */
		const names = new Map(
			wanted.length > MOST_NAMED ? [] : wanted.map((id) => [id, this.#nameOf(id)])
		);
		let answer: DeleteDone = { ...NOTHING_DONE };
		const forgotten = this.#takeOff(wanted);
		try {
			for (let at = 0; at < wanted.length; at += MOST_IN_ONE_PRESS) {
				const chunk = wanted.slice(at, at + MOST_IN_ONE_PRESS);
				const one = await api.post<DeleteDone>('/assets/delete', {
					body: { asset_ids: chunk, mode }
				});
				if (one.job_id) tasks.push({ jobId: one.job_id, ids: chunk });
				else answer = addedUp(answer, one);
			}
		} catch (failure) {
			this.#selection.clear();
			const handed = new Set(tasks.flatMap((one) => one.ids));
			filesLeaving.release(wanted.filter((id) => !handed.has(id)));
			if (tasks.length) deletes.follow(tasks, mode);
			this.#readBack();
			toasts.show(
				failure instanceof ApiError
					? (failure.detail ?? failure.message)
					: "Sift couldn't remove what you selected",
				{ tone: 'error', failure }
			);
			return;
		}
		this.#selection.clear();
		if (tasks.length) {
			deletes.follow(tasks, mode);
			// The server leaves a task's files out of every read now: each wall reads once, and the
			// files the wall had not loaded take the place of those it forgot.
			libraryChanges.changed();
			return;
		}

		/* Done while the request waited: the ones refused are read back, every wall told once. */
		filesLeaving.release(wanted);
		if (answer.skipped > 0) this.#readBack();
		else if (!forgotten) this.#around.refresh?.();
		/* Said once; it settles pairs on the duplicate screens. */
		if (answer.changed > 0 && answer.skipped === 0) libraryChanges.changed();
		if (answer.changed > 0) this.#sayGone(wanted, names, answer, mode);
		announceKept(answer);
	}

	/** What a delete took, the one file by its name and every copy counted, as the question and the
	 * task's note count them; a file that has left Sift has no page to link. */
	#sayGone(
		wanted: readonly string[],
		names: ReadonlyMap<string, string | null>,
		answer: DeleteDone,
		mode: DeleteMode
	): void {
		const single = answer.changed === 1;
		const kept = new Set((answer.left ?? []).map((one) => one.asset_id));
		const went = wanted.filter((id) => !kept.has(id));
		const only = went.length === 1 ? names.get(went[0]) : null;
		const file = only ?? 'the file';
		const copies = answer.changed + (answer.extra_copies ?? 0);
		const what = single ? file : `${counted(answer.changed)} files`;
		const taken = single ? withCopies(file, 1, copies) : copiesSaid(answer.changed, copies);
		toasts.show(
			mode === 'sift'
				? `Removed ${what} from Sift. The ${single ? 'file is' : 'files are'} still on disk.`
				: `Deleted ${taken} from disk`,
			{ tone: 'success' }
		);
	}

	async save(ids: string[]): Promise<void> {
		const only = ids.length === 1 ? this.#around.lookup(ids[0]) : undefined;
		if (only) {
			await saveAsset(only);
			this.#selection.clear();
			return;
		}
		const chosen = ids
			.map((id) => this.#around.lookup(id))
			.filter((asset): asset is Item => asset !== undefined && !asset.concealed);
		/* Awaited: it checks each file is there before claiming the download. */
		await saveEach(chosen);
		this.#selection.clear();
	}

	/** One value for the set; a failure part-way stops. */
	async rate(ids: string[], rating: number | null): Promise<void> {
		const before = ids.map((id) => this.#around.lookup(id));
		for (const one of before) {
			if (!one) continue;
			this.#around.setState?.(one.id, { favorite: one.favorite, rating });
		}
		const done = await overChunks(ids, (chunk) =>
			api.post<BulkWriteDone>('/assets/rating', { body: { asset_ids: chunk, rating } })
		);
		if (done.skipped > 0) {
			// Every row back, and a re-read.
			for (const one of before) {
				if (!one) continue;
				this.#around.setState?.(one.id, { favorite: one.favorite, rating: one.rating });
			}
			announceSkipped(done);
			this.#around.refresh?.();
			this.#selection.clear();
			return;
		}
		for (const one of before) {
			if (!one) continue;
			this.#around.setState?.(
				one.id,
				{ favorite: one.favorite, rating },
				this.#around.stillBelongs
			);
		}
		if (!this.#around.setState) this.#around.refresh?.();
		if (done.changed === 0 && ids.length > 1)
			toasts.show(ratingScale.already(rating), { tone: 'success' });
		this.#done(
			done.changed,
			before,
			(one) => (one.rating ?? null) !== rating,
			ratingScale.given(rating)
		);
		this.#selection.clear();
	}

	/**
	 * What landed, on what, as a person would say it, with the name as a link (`ToastPiece`). The
	 * names come from the caller's picks; without one, the count.
	 */
	#landed(ids: string[], chosen: readonly Choice[], kind: LandedKind, done: FilesAdded): void {
		const one = LANDED[kind];
		if (done.changed === 0) {
			if (done.skipped < ids.length)
				toasts.show([`${one.already} `, ...linksTo(one.wall, kind, chosen)], { tone: 'success' });
			return;
		}
		/* What the server changed, not what was asked for; on several things a file is counted once. */
		const landed = Math.min(done.changed, ids.length - done.skipped);
		const single = landed === 1;
		/* With more than one picked, which of them it was is the server's to say. */
		const name = single && ids.length === 1 ? this.#nameOf(ids[0]) : null;
		const which = name ? { id: ids[0], name } : single && ids.length > 1 ? done.only : null;
		const several = ids.length === 1 ? 'The file' : 'One file';
		const files = single ? several : `${counted(landed)} files`;
		const does = ` ${single ? 'was' : 'were'} ${chosen.length === 1 ? one.lead : one.many} `;
		toasts.show(
			[
				...(which ? [thing('asset', which.id, which.name), does] : [files + does]),
				...linksTo(one.wall, kind, chosen)
			],
			{ tone: 'success' }
		);
	}

	/** One request; nothing is removed. */
	async tag(
		ids: string[],
		chosen: readonly Choice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			const done = await tags.assign(
				ids,
				chosen.map((one) => one.id)
			);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'tag', done);
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the tags", { tone: 'error', failure: error });
			return null;
		}
	}

	async collect(
		ids: string[],
		chosen: readonly Choice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			// One request per collection, in turn, so a failure is one message.
			const each: FilesAdded[] = [];
			for (const one of chosen) each.push(await collections.add(one.id, ids));
			const done = mergeBulk(each);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'collection', done);
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (failure) {
			// A cap the server words for the person (a guest's collection is full) is said as it is.
			const said = failure instanceof ApiError && failure.said;
			toasts.show(said ? failure.message : "Sift couldn't add the files to the Collection", {
				tone: 'error',
				failure
			});
			return null;
		}
	}

	async assign(
		ids: string[],
		chosen: readonly Choice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			const done = await people.assign(
				ids,
				chosen.map((one) => one.id)
			);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'person', done);
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the person to the files", { tone: 'error', failure: error });
			return null;
		}
	}

	async site(
		ids: string[],
		chosen: readonly Choice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			const done = await people.filedUnder(
				ids,
				chosen.map((one) => one.id)
			);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'site', done);
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the files to the Site", { tone: 'error', failure: error });
			return null;
		}
	}

	async photoSet(
		ids: string[],
		chosen: readonly Choice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			// One request per set, in turn.
			const each: FilesAdded[] = [];
			for (const one of chosen) each.push(await photoSets.add(one.id, ids));
			const done = mergeBulk(each);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'photo_set', done);
			announceSkipped(done, 'picture');
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the files to the Photo Set", {
				tone: 'error',
				failure: error
			});
			return null;
		}
	}

	/** A file carries ONE song, so it moves to this one. */
	async song(
		ids: string[],
		chosen: readonly Choice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		const one = chosen[0];
		if (!one) return null;
		try {
			const done = await songs.add(one.id, ids);
			libraryChanges.changed();
			this.#landed(ids, [one], 'song', done);
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the files to the song", { tone: 'error', failure: error });
			return null;
		}
	}

	/** Through the server's file-moving route, where the checks and the undo record live. */
	async move(
		ids: string[],
		folderId: string,
		locationId: string | null = null,
		folderName: string | null = null
	): Promise<void> {
		if (ids.length === 0 || !folderId) return;
		// One request per chunk; a refusal is reported once at the end. A copy is named for one file.
		const copy = ids.length === 1 && locationId !== null ? { location_id: locationId } : {};
		/* Files going to another drive are copied and checked by a task; the answer says how many. */
		let queued = 0;
		const left: FileLeft[] = [];
		let last: Partial<components['schemas']['MoveManyDone']> = {};
		const done = await overChunks(ids, async (chunk) => {
			const answer = await api.post<components['schemas']['MoveManyDone']>('/assets/move', {
				body: { asset_ids: chunk, folder_id: folderId, ...copy }
			});
			queued += answer.queued;
			if (answer.undo) last = answer;
			left.push(...(answer.left ?? []));
			return answer;
		});
		this.#selection.clear();
		/* The files not named as left, which are those moved or handed to the task. */
		const kept = new Set(left.map((one) => one.asset_id));
		const went = ids.filter((id) => !kept.has(id));
		if (done.changed > 0) {
			libraryChanges.changed();
			const to = folderName ? [' to ', thing('folder', folderId, folderName)] : [];
			const words = sayable(['Moved ', this.#oneOf(went, done.changed), ...to]);
			/* Only where it takes back these files and no others: the task's own join their line. */
			const { undo, undo_files: takes } = last;
			const theirs = undo && takes === done.changed && (queued === 0 || undo.kind === 'move');
			toasts.show(words, {
				tone: 'success',
				...(theirs
					? { action: { label: 'Undo', run: () => void takeBack(undo, wordsOf(words)) } }
					: {})
			});
		}
		if (queued > 0) {
			toasts.show(
				sayable([
					'Moving ',
					this.#oneOf(went, queued),
					' to another drive. You can follow the move under Settings > Tasks and Activity.'
				]),
				{ tone: 'success' }
			);
		}
		if (done.skipped > 0) {
			// The server's sentence says how to fix it.
			const reason = reasonFor(done, done.skipped);
			const why = reason ? `. ${reason}` : '';
			toasts.show(
				left.length > 0
					? [...leftNamed(left, done.skipped, ''), ` couldn't be moved${why}`]
					: (reason ?? "Sift couldn't move some of the files"),
				{ tone: 'error' }
			);
		}
	}

	/** The one file it could be, by name and linked, or how many of them. */
	#oneOf(ids: readonly string[], count: number): string | ToastPiece {
		if (count !== 1) return `${counted(count)} files`;
		if (ids.length !== 1) return 'one file';
		const name = this.#nameOf(ids[0]);
		return name ? thing('asset', ids[0], name) : 'the file';
	}

	async copyLink(id: string): Promise<void> {
		const url = new URL(`/asset/${id}`, location.origin).href;
		if (await copyText(url)) {
			toasts.show('Link copied', { tone: 'success' });
		} else {
			toasts.show("The link couldn't be copied", { tone: 'error' });
		}
	}
}
