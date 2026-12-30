// SPDX-License-Identifier: AGPL-3.0-or-later
/* What is done to everything a wall matches: each act is one request and a task, followed by its
 * toast (`KeptSelection.follow`). The acts over files held by id are `AssetActions`. */

import { api } from '$lib/api/client';
import type { PickChoice, PickLanded, VerbPick } from '$lib/components/common/verbs';
import { songs } from '$lib/entity/songs.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { overFiles, type FilesWritten } from '$lib/library/bulk';
import { collections } from '$lib/library/collections.svelte';
import type { Everything } from '$lib/library/kept-selection.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { setFilesPinned } from '$lib/library/pinning.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { DeleteMode } from './actions.svelte';
import type { FileVerbHandlers } from './verbs';
import { said, type WallPicks } from './wall-picks.svelte';

type Lists = Pick<FileVerbHandlers, 'tag' | 'collect' | 'photoSet' | 'song'>;
type Send = () => Promise<Pick<FilesWritten, 'job_id'>>;

export class EverythingActions {
	#picks: WallPicks;

	constructor(picks: WallPicks) {
		this.#picks = picks;
	}

	/** Send it, and follow its task. A refusal is said in the server's words, and leaves the
	 * selection as it is unless the server no longer has it. */
	async #press(whole: Everything, send: Send, unsaid: string): Promise<boolean> {
		try {
			const { job_id: jobId } = await send();
			if (jobId) void whole.kept.follow(jobId, whole.count);
			return true;
		} catch (failure) {
			toasts.show(said(failure) ?? unsaid, { tone: 'error', failure });
			void this.#picks.refused();
			return false;
		}
	}

	/** The act is the last of this selection: it lets go once the task has it. */
	async #last(whole: Everything, send: Send, unsaid: string): Promise<void> {
		if (await this.#press(whole, send, unsaid)) this.#picks.clear();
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

	rate(whole: Everything, rating: number | null): Promise<void> {
		return this.#last(
			whole,
			() =>
				overFiles(whole, (files) =>
					api.post<FilesWritten>('/assets/rating', { body: { ...files, rating } })
				),
			"Sift couldn't save the ratings"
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

	/* A list's rows over everything: nothing says which of them the files are on already, so none
	 * wears a tick and a press only adds. */
	#list(
		whole: Everything,
		list: VerbPick,
		put: (choice: PickChoice) => Promise<FilesWritten>,
		unsaid: string
	): VerbPick {
		return {
			...list,
			already: undefined,
			unpick: undefined,
			pick: async (_ids, choice): Promise<PickLanded> =>
				(await this.#press(whole, () => put(choice), unsaid)) ? 'landed' : 'refused'
		};
	}

	/** The verbs' handlers over everything; the ids a surface hands them name nothing. */
	handlers(whole: Everything, lists: Lists, favorite: boolean) {
		return {
			tag: this.#list(
				whole,
				lists.tag,
				(one) => tags.assign(whole, [one.id]),
				"Sift couldn't add the tags"
			),
			collect: this.#list(
				whole,
				lists.collect,
				(one) => collections.add(one.id, whole),
				"Sift couldn't add the files to the Collection"
			),
			photoSet: this.#list(
				whole,
				lists.photoSet,
				(one) => photoSets.add(one.id, whole),
				"Sift couldn't add the files to the Photo Set"
			),
			song: this.#list(
				whole,
				lists.song,
				(one) => songs.add(one.id, whole),
				"Sift couldn't add the files to the song"
			),
			favorite: () => void this.favorite(whole, favorite),
			rate: (_ids: string[], rating: number | null) => void this.rate(whole, rating)
		};
	}
}
