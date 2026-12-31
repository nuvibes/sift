// SPDX-License-Identifier: AGPL-3.0-or-later
/* What is done to everything a wall matches: each act is one request and a task, followed by its
 * toast (`KeptSelection.follow`). The acts over files held by id are `AssetActions`. */

import { api } from '$lib/api/client';
import type { OnAlready, PickChoice, PickLanded, VerbPick } from '$lib/components/common/verbs';
import { songs } from '$lib/entity/songs.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { overFiles, type FilesWritten } from '$lib/library/bulk';
import { collections } from '$lib/library/collections.svelte';
import { NO_PIN, UNDO_HIDING, wantsAPin } from '$lib/library/hiding';
import type { Everything, Told } from '$lib/library/kept-selection.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { setFilesPinned } from '$lib/library/pinning.svelte';
import { ratingScale } from '$lib/library/rating.svelte';
import type { components } from '$lib/api/schema';
import { toasts } from '$lib/shell/toasts.svelte';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
import type { DeleteMode } from './actions.svelte';
import type { FileVerbHandlers } from './verbs';
import { said, type WallPicks } from './wall-picks.svelte';

type Lists = Pick<FileVerbHandlers, 'tag' | 'collect' | 'photoSet' | 'song'>;
type OnEvery = components['schemas']['Memberships'];
type Send = () => Promise<Pick<FilesWritten, 'job_id'>>;

export class EverythingActions {
	#picks: WallPicks;

	constructor(picks: WallPicks) {
		this.#picks = picks;
	}

	/** Send it, and follow its task. A refusal is said in the server's words, and leaves the
	 * selection as it is unless the server no longer has it. */
	async #press(whole: Everything, send: Send, unsaid: string, told?: Told): Promise<boolean> {
		try {
			await whole.kept.act(send, whole.count, told);
			return true;
		} catch (failure) {
			toasts.show(wantsAPin(failure) ? NO_PIN : (said(failure) ?? unsaid), {
				tone: 'error',
				failure
			});
			void this.#picks.refused();
			return false;
		}
	}

	/** The act is the last of this selection: it lets go once the task has it. */
	async #last(whole: Everything, send: Send, unsaid: string, told?: Told): Promise<void> {
		if (await this.#press(whole, send, unsaid, told)) this.#picks.clear();
	}

	favorite(whole: Everything, favorite: boolean): Promise<void> {
		return this.#last(
			whole,
			() =>
				overFiles(whole, (files) =>
					api.post<FilesWritten>('/assets/favorite', { body: { ...files, favorite } })
				),
			"Sift couldn't update Favorites"
		);
	}

	/** The task's row is on a page every admin reads, so its note never says which rating it was:
	 * the one who gave it is told here. */
	rate(whole: Everything, rating: number | null): Promise<void> {
		return this.#last(
			whole,
			() =>
				overFiles(whole, (files) =>
					api.post<FilesWritten>('/assets/rating', { body: { ...files, rating } })
				),
			"Sift couldn't save the ratings",
			{ wording: (note) => note.replace(/^Saved the ratings? of/, ratingScale.given(rating)) }
		);
	}

	pin(whole: Everything, pinned: boolean): Promise<void> {
		return this.#last(whole, () => setFilesPinned(whole, pinned), "Sift couldn't pin the files");
	}

	move(whole: Everything, folderId: string): Promise<void> {
		return this.#last(
			whole,
			() =>
				overFiles(whole, (files) =>
					api.post<FilesWritten>('/assets/move', { body: { ...files, folder_id: folderId } })
				),
			"Sift couldn't move the files"
		);
	}

	remove(whole: Everything, mode: DeleteMode): Promise<void> {
		return this.#last(
			whole,
			() =>
				overFiles(whole, (files) =>
					api.post<FilesWritten>('/assets/delete', { body: { ...files, mode } })
				),
			"Sift couldn't remove what you selected"
		);
	}

	/** Hide them, or bring them back. The task's row never says which way, so its note is told here;
	 * with Hidden locked the note counts nothing. An Undo only where the selection held none hidden
	 * before a hide, or none that was not before an unhide: it would move those too. */
	hide(whole: Everything, hide: boolean): Promise<void> {
		const held = whole.inHidden;
		const allOneWay = hide
			? held === 'none' || (held === 'unknown' && !vault.unlocked)
			: held === 'all' || held === 'unknown';
		const send = (vaulted: boolean) => () =>
			overFiles(whole, (files) =>
				api.post<FilesWritten>('/assets/vault', { body: { ...files, vault: vaulted } })
			);
		const wording = (hid: boolean) => (note: string) => {
			// It changed none of them, and says so.
			if (note && !/^Updated Hidden for/.test(note)) return note;
			const did = hid ? 'Hid' : 'Unhid';
			const what = note
				? note.replace(/^Updated Hidden for/, did)
				: `${did} the files you selected.`;
			if (!hid) return what;
			return vault.unlocked
				? `${what} They still show because Hidden is unlocked.`
				: `${what} Unlock Hidden to see what you hid.`;
		};
		const unsaid = (hid: boolean) =>
			hid ? "Sift couldn't hide what you chose" : "Sift couldn't unhide what you chose";
		const undo = async () => {
			if (hide && !vault.unlocked && !(await vaultPrompt.opened(UNDO_HIDING))) {
				toasts.show("Sift couldn't unhide the files, because Hidden is locked", { icon: 'lock' });
				return;
			}
			await this.#press(whole, send(!hide), unsaid(!hide), { wording: wording(!hide) });
		};
		return this.#last(whole, send(hide), unsaid(hide), {
			wording: wording(hide),
			...(allOneWay ? { undo: () => void undo() } : {})
		});
	}

	/* What every file of a selection is on, asked once a selection until something is written. */
	#onAll: { of: Everything; answer: Promise<OnEvery> } | null = null;

	#onEvery(whole: Everything): Promise<OnEvery> {
		if (this.#onAll?.of !== whole) {
			const body = { selection: whole.asked };
			const answer = api.post<OnEvery>('/assets/memberships', { body });
			this.#onAll = { of: whole, answer };
			// Not kept where it could not be read: the next opening asks again.
			answer.catch(() => (this.#onAll = null));
		}
		return this.#onAll.answer;
	}

	/* A list's rows over everything: a tick on what every file is on, which a press takes off. What
	 * only some are on wears none, and a press puts the rest on it. */
	#list(
		whole: Everything,
		list: VerbPick,
		on: (answer: OnEvery) => components['schemas']['Membership'] | null | undefined,
		put: (choice: PickChoice, add: boolean) => Promise<FilesWritten>,
		unsaid: string
	): VerbPick {
		const press = async (choice: PickChoice, add: boolean): Promise<PickLanded> => {
			this.#onAll = null;
			const why = add ? unsaid : `Sift couldn't remove ${choice.name}. Try again.`;
			return (await this.#press(whole, () => put(choice, add), why)) ? 'landed' : 'refused';
		};
		return {
			...list,
			already: async () => {
				const all = on(await this.#onEvery(whole))?.all ?? [];
				return Object.fromEntries(all.map((id): [string, OnAlready] => [id, 'all']));
			},
			pick: (_ids, choice) => press(choice, true),
			unpick: (_ids, choice) => press(choice, false)
		};
	}

	/** The verbs' handlers over everything; the ids a surface hands them name nothing. */
	handlers(whole: Everything, lists: Lists, favorite: boolean) {
		return {
			tag: this.#list(
				whole,
				lists.tag,
				(on) => on.tags,
				(one, add) => tags.assign(whole, [one.id], add),
				"Sift couldn't add the Tags"
			),
			collect: this.#list(
				whole,
				lists.collect,
				(on) => on.collections,
				(one, add) =>
					add ? collections.add(one.id, whole) : collections.removeItems(one.id, whole),
				"Sift couldn't add the files to the Collection"
			),
			photoSet: this.#list(
				whole,
				lists.photoSet,
				(on) => on.photo_sets,
				(one, add) => (add ? photoSets.add(one.id, whole) : photoSets.remove(one.id, whole)),
				"Sift couldn't add the files to the Photo Set"
			),
			song: this.#list(
				whole,
				lists.song,
				(on) => on.songs,
				(one, add) => (add ? songs.add(one.id, whole) : songs.remove(one.id, whole)),
				"Sift couldn't add the files to the Song"
			),
			favorite: () => void this.favorite(whole, favorite),
			rate: (_ids: string[], rating: number | null) => void this.rate(whole, rating)
		};
	}
}
