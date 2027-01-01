import { copiesSaid, counted, withCopies } from '$lib/entity/entity-counts';
import { api, ApiError } from '$lib/api/client';
import { copyText } from '$lib/shell/clipboard';
import { saveAsset, saveEach } from '$lib/capture/copy-out';
import { collections } from '$lib/library/collections.svelte';
import type { Selection } from '$lib/components/common/selection.svelte';
import { announceLanded, type Landed, type LandedKind } from './landed';
import {
	thing,
	wordsOf,
	type ToastPiece,
	type ToastWords
} from '$lib/components/common/toast-pieces';
import type { Choice } from '$lib/components/common/PickDialog.svelte';
import { askedOf, settleTyped, type PickChoice } from '$lib/components/common/verbs';
import { inParts, setHidden as applyHidden, type FilesHidden } from '$lib/library/hiding';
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
import { moveBack } from '$lib/library/take-back';

export type Actionable = Pick<
	components['schemas']['AssetSummary'],
	'id' | 'media_type' | 'favorite' | 'rating' | 'concealed' | 'original_filename'
> &
	Partial<Pick<components['schemas']['AssetSummary'], 'hidden' | 'pinned'>>;

export interface PutOnHow {
	keepSelection?: boolean;
	undone?: () => void;
}

export interface Surroundings<Item extends Actionable> {
	lookup: (id: string) => Item | undefined;
	selection: Selection;
	setState?: (
		id: string,
		state: OpinionPatch,
		keep?: (item: { favorite: boolean }) => boolean
	) => void;
	forget?: (id: string) => void;
	forgetMany?: (ids: readonly string[]) => void;
	refresh?: () => void;
	stillBelongs?: (item: { favorite: boolean }) => boolean;
	showingHidden?: () => boolean;
}

export type DeleteMode = 'sift' | 'disk';

const MOST_NAMED = 20;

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
		in_use_by_sift:
			one.in_use + two.in_use > 0 &&
			[one, two].every((part) => part.in_use === 0 || part.in_use_by_sift),
		other_reason: one.other_reason ?? two.other_reason,
		other_reason_many: one.other_reason_many ?? two.other_reason_many,
		extra_copies: (one.extra_copies ?? 0) + (two.extra_copies ?? 0),
		left: [...(one.left ?? []), ...(two.left ?? [])],
		job_id: null
	};
}

type DeleteProgress = components['schemas']['DeleteProgress'];

export const FOLLOW_EVERY_MS = 1500;

const ENDED: readonly string[] = ['done', 'failed', 'canceled'];

function deletingWords(done: number, of: number, mode: DeleteMode): string {
	return mode === 'disk'
		? `Deleting ${counted(done)} of ${counted(of)} files`
		: `Removing ${counted(done)} of ${counted(of)} files from Sift`;
}

function pausedWords(done: number, of: number, mode: DeleteMode): string {
	return mode === 'disk'
		? `Paused. ${counted(done)} of ${counted(of)} files deleted.`
		: `Paused. ${counted(done)} of ${counted(of)} files removed from Sift.`;
}

interface Followed {
	jobId: string;
	ids: string[];
	pending: Set<string>;
	progress: number;
	state: string;
	note: string | null;
	left: readonly FileLeft[];
}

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

function reached(run: DeleteRun): { done: number; total: number } {
	const total = run.followed.reduce((sum, one) => sum + one.ids.length, 0);
	const done = Math.round(
		run.followed.reduce((sum, one) => sum + one.progress * one.ids.length, 0)
	);
	return { done, total };
}

function finalWords(run: DeleteRun, back: number): ToastWords {
	const notes = run.followed.map((one) => one.note).filter((one): one is string => !!one);
	const left = run.followed.flatMap((one) => one.left);
	const canceled = run.followed.some((one) => one.state === 'canceled');
	if (notes.length) {
		const said = notes.join(' ');
		if (canceled || left.length === 0) return said;
		return [
			`${said} `,
			...leftNamed(left, back, ''),
			back === 1 ? " wasn't changed." : " weren't changed."
		];
	}
	if (run.followed.some((one) => one.state === 'failed'))
		return "Sift couldn't delete all of the files. See why in Activity.";
	const { done, total } = reached(run);
	if (canceled)
		return run.mode === 'disk'
			? `Canceled. ${counted(done)} of ${counted(total)} files deleted.`
			: `Canceled. ${counted(done)} of ${counted(total)} files removed from Sift.`;
	const verb = run.mode === 'disk' ? 'deleted' : 'removed';
	if (back > 0)
		return sayable([
			...leftNamed(left, back, back === 1 ? 'One file' : `${counted(back)} files`),
			back === 1 ? ` wasn't ${verb}` : ` weren't ${verb}`
		]);
	return deletingWords(done, total, run.mode);
}

class DeleteFollower {
	#runs = new Map<DeleteMode, DeleteRun>();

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

	async #cancel(run: DeleteRun): Promise<void> {
		for (const one of run.followed) {
			if (ENDED.includes(one.state)) continue;
			await api.post(`/jobs/${one.jobId}/cancel`).catch(() => undefined);
		}
	}

	async #follow(run: DeleteRun) {
		const turn = accountTurn();
		for (;;) {
			await new Promise((resume) => setTimeout(resume, FOLLOW_EVERY_MS));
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
					'Sift lost track of this task. Check whether it finished in Activity.',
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
			const going = run.followed.filter((one) => !ENDED.includes(one.state));
			const words = going.every((one) => one.state === 'paused') ? pausedWords : deletingWords;
			toasts.advance(run.toast, { value: done, max: total }, words(done, total, run.mode));
		}
	}

	#end(run: DeleteRun, words: ToastWords, tone: 'info' | 'error'): void {
		this.#runs.delete(run.mode);
		filesLeaving.release(run.followed.flatMap((one) => one.ids));
		libraryChanges.changed();
		if (toasts.has(run.toast)) toasts.settle(run.toast, words, tone);
		else if (tone === 'error') toasts.show(words, { tone });
	}

	async #ask(one: Followed): Promise<void> {
		if (ENDED.includes(one.state)) return;
		const answer = await api.post<DeleteProgress>('/assets/delete/progress', {
			body: { job_id: one.jobId, asset_ids: [...one.pending] }
		});
		const gone = answer.gone.filter((id) => one.pending.has(id));
		for (const id of gone) one.pending.delete(id);
		if (gone.length) filesGone.left(gone);
		one.progress = answer.progress;
		one.state = answer.state;
		one.note = answer.note ?? null;
		one.left = answer.left ?? [];
	}
}

export const deletes = new DeleteFollower();

export class AssetActions<Item extends Actionable> {
	#around: Surroundings<Item>;

	constructor(around: Surroundings<Item>) {
		this.#around = around;
	}

	#nameOf(id: string): string | null {
		const held = this.#around.lookup(id);
		return held && !held.concealed ? held.original_filename || null : null;
	}

	get #selection(): Selection {
		return this.#around.selection;
	}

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
		const done = await setFilesPinned(ids, pinned);
		if (done.skipped > 0) {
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
		this.#around.refresh?.();
		this.#done(
			done.changed,
			before,
			(one) => !!one.pinned !== pinned,
			pinned ? 'Pinned' : 'Unpinned'
		);
		this.#selection.clear();
	}

	async favorite(ids: string[]): Promise<void> {
		const wanted = ids.some((id) => !this.#around.lookup(id)?.favorite);
		const before = ids.map((id) => this.#around.lookup(id));
		for (const one of before) {
			if (!one) continue;
			this.#around.setState?.(one.id, { favorite: wanted, rating: one.rating });
		}
		const done = await overChunks(ids, (chunk) =>
			api.post<BulkWriteDone>('/assets/favorite', { body: { asset_ids: chunk, favorite: wanted } })
		);
		if (done.skipped > 0) {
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
				{ favorite: wanted, rating: one.rating },
				this.#around.stillBelongs
			);
		}
		if (!this.#around.setState) this.#around.refresh?.();
		this.#done(
			done.changed,
			before,
			(one) => one.favorite !== wanted,
			wanted ? 'Favorited' : 'Unfavorited'
		);
		this.#selection.clear();
	}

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

	async hide(ids: string[], hide: boolean): Promise<void> {
		const leaves = hide ? !vault.unlocked : (this.#around.showingHidden?.() ?? false);
		if (leaves) filesGone.left(ids);
		const moved = await applyHidden(ids, hide, {
			noun: 'file',
			named: (id) => {
				const name = this.#around.lookup(id)?.original_filename;
				return name ? thing('asset', id, name) : undefined;
			},
			set: (id, wanted) => api.put(`/assets/${id}/vault`, { body: { vault: wanted } }),
			setMany: inParts((wanted, vault) =>
				api.post<FilesHidden>('/assets/vault', { body: { asset_ids: wanted, vault } })
			),
			forget: leaves ? (id) => this.#around.forget?.(id) : undefined,
			restore: () => this.#readBack(),
			stays: !leaves
		});
		if (moved.length === 0) return;
		this.#selection.clear();
		if (!leaves) libraryChanges.changed();
		if (leaves && !this.#around.forget) this.#around.refresh?.();
	}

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

	#takeOff(wanted: string[]): boolean {
		const { forget, forgetMany } = this.#around;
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
			libraryChanges.changed();
			return;
		}

		filesLeaving.release(wanted);
		if (answer.skipped > 0) this.#readBack();
		else if (!forgotten) this.#around.refresh?.();
		if (answer.changed > 0 && answer.skipped === 0) libraryChanges.changed();
		if (answer.changed > 0) this.#sayGone(wanted, names, answer, mode);
		announceKept(answer);
	}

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
				? `Removed ${what} from Sift. The ${single ? 'file is' : 'files are'} still on your disk.`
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
		await saveEach(chosen);
		this.#selection.clear();
	}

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

	#landed(ids: string[], chosen: readonly Choice[], kind: LandedKind, done: Landed): void {
		announceLanded(ids, chosen, kind, done, (id) => this.#nameOf(id));
	}

	async tag(
		ids: string[],
		chosen: readonly PickChoice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			const asked = askedOf(chosen);
			const done = asked.typed
				? await tags.assign(ids, asked.ids, true, asked.typed.name)
				: await tags.assign(ids, asked.ids);
			settleTyped(asked.typed, done.tag);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'tag', { ...done, undone: how.undone });
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the Tags", { tone: 'error', failure: error });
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
			const each: FilesAdded[] = [];
			for (const one of chosen) each.push(await collections.add(one.id, ids));
			const done = mergeBulk(each);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'collection', done);
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (failure) {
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
		chosen: readonly PickChoice[],
		how: PutOnHow = {}
	): Promise<BulkWriteDone | null> {
		if (chosen.length === 0) return null;
		try {
			const asked = askedOf(chosen);
			const done = asked.typed
				? await people.assign(ids, asked.ids, true, asked.typed.name)
				: await people.assign(ids, asked.ids);
			settleTyped(asked.typed, done.person);
			libraryChanges.changed();
			this.#landed(ids, chosen, 'person', { ...done, undone: how.undone });
			announceSkipped(done);
			if (!how.keepSelection) this.#selection.clear();
			return done;
		} catch (error) {
			toasts.show("Sift couldn't add the Person to the files", { tone: 'error', failure: error });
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
			toasts.show("Sift couldn't add the files to the Song", { tone: 'error', failure: error });
			return null;
		}
	}

	async move(
		ids: string[],
		folderId: string,
		locationId: string | null = null,
		folderName: string | null = null
	): Promise<void> {
		if (ids.length === 0 || !folderId) return;
		const copy = ids.length === 1 && locationId !== null ? { location_id: locationId } : {};
		let queued = 0;
		const left: FileLeft[] = [];
		const moves: string[] = [];
		const done = await overChunks(ids, async (chunk) => {
			const answer = await api.post<components['schemas']['MoveManyDone']>('/assets/move', {
				body: { asset_ids: chunk, folder_id: folderId, ...copy }
			});
			queued += answer.queued;
			moves.push(...(answer.moves ?? []));
			left.push(...(answer.left ?? []));
			return answer;
		});
		this.#selection.clear();
		const kept = new Set(left.map((one) => one.asset_id));
		const went = ids.filter((id) => !kept.has(id));
		if (done.changed > 0) {
			libraryChanges.changed();
			const to = folderName ? [' to ', thing('folder', folderId, folderName)] : [];
			const words = sayable(['Moved ', this.#oneOf(went, done.changed), ...to]);
			toasts.show(words, {
				tone: 'success',
				...(moves.length > 0
					? { action: { label: 'Undo', run: () => void moveBack(moves, wordsOf(words)) } }
					: {})
			});
		}
		if (queued > 0) {
			toasts.show(
				sayable([
					'Moving ',
					this.#oneOf(went, queued),
					' to another drive. You can follow the move in Settings > Tasks and Activity.'
				]),
				{ tone: 'success' }
			);
		}
		if (done.skipped > 0) {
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
			toasts.show("Sift couldn't copy the link", { tone: 'error' });
		}
	}
}
