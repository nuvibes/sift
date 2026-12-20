// SPDX-License-Identifier: AGPL-3.0-or-later
/* Several folders picked on Browse, picked as every wall picks (`TileGesture`) and told one thing
 * together through the same rows and writes as `Settings > Folders` (`pickedFolderVerbs`). */

import { api } from '$lib/api/client';
import { Selection } from '$lib/components/common/selection.svelte';
import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
import type { Verb } from '$lib/components/common/verbs';
import { session } from '$lib/shell/session.svelte';
import { vault } from '$lib/shell/vault.svelte';
import { setHidden } from './hiding';
import { pickedFolderVerbs } from './folder-verbs';
import { swapVerb } from './browse-folder-verbs';
import { createSetVerb, createSetsFrom } from './folder-photo-sets';
import { swapMode } from '$lib/swap/mode.svelte';
import {
	actsOn,
	enrichFolders,
	hideFoldersWith,
	keepFoldersFromSwaps,
	keepFoldersLocal,
	scanFolders,
	type PickedAt
} from './folders-picked';
import type { Folder } from './tree';

interface Around {
	/** Every folder this screen knows, by id. */
	folder: (id: string) => Folder | undefined;
	/** The folders drawn, in their order: what a run and a menu's targets resolve against. */
	drawn: () => string[];
	share: (folders: Folder[]) => void;
	/** Read the folders again after a press that changed them. */
	reload: () => Promise<void>;
}

export class BrowseFolderPicks {
	readonly selection = new Selection();
	readonly gesture: TileGesture;
	readonly #around: Around;
	readonly at: PickedAt;

	constructor(around: Around) {
		this.#around = around;
		this.gesture = new TileGesture(this.selection, around.drawn);
		this.at = {
			parentOf: (id) => around.folder(id)?.parent_id,
			nameOf: (id) => around.folder(id)?.name ?? 'A folder',
			placeOf: (id) => {
				const folder = around.folder(id);
				return folder && { rootId: folder.root_id, top: folder.parent_id === null };
			}
		};
	}

	/** What a row's menu acts on: everything picked when the row is, that row alone otherwise. */
	targets(id: string): string[] {
		return actsOn(this.selection, id, this.#around.drawn());
	}

	/** The rows for several picked folders. */
	verbs(ids: string[]): Verb[] {
		const every = (has: (folder: Folder) => boolean) =>
			ids.length > 0 &&
			ids.every((id) => {
				const folder = this.#around.folder(id);
				return folder !== undefined && has(folder);
			});
		const settled = (pressed: Promise<unknown>) =>
			void pressed.then(() => {
				this.selection.clear();
				return this.#around.reload();
			});
		const rows = pickedFolderVerbs({
			isAdmin: session.isAdmin,
			ids,
			hidden: every((folder) => folder.hidden === true),
			keptLocal: every((folder) => folder.keep_local === true),
			keptFromSwaps: every((folder) => folder.keep_from_swaps === true),
			handlers: {
				enrich: (on) => settled(enrichFolders(on, this.at)),
				scan: (on) => settled(scanFolders(on, this.at)),
				hide: (on, hidden) => settled(this.#hide(on, hidden)),
				share: session.isAdmin ? (on) => this.#share(on) : undefined,
				keepLocal: (on, kept) => settled(keepFoldersLocal(on, kept, this.at)),
				keepFromSwaps: (on, kept) => settled(keepFoldersFromSwaps(on, kept, this.at))
			}
		});
		if (!session.isAdmin) return rows;
		const inSwap = ids.every((id) => swapMode.has('folder', id));
		const create = createSetVerb(() => settled(createSetsFrom(ids, () => undefined)));
		return [create, ...rows, swapVerb(inSwap, () => this.swap(ids))];
	}

	/** Offer the folders in a swap, opening swap mode, or take them all back out of it. */
	swap(ids: readonly string[]): void {
		const inSwap = ids.every((id) => swapMode.has('folder', id));
		if (!swapMode.on) swapMode.enter();
		for (const id of ids) {
			if (inSwap) swapMode.drop('folder', id);
			else if (!swapMode.has('folder', id)) {
				swapMode.toggle({ kind: 'folder', id, name: this.at.nameOf(id) });
			}
		}
	}

	#share(ids: string[]): void {
		this.#around.share(
			ids.flatMap((id) => {
				const folder = this.#around.folder(id);
				return folder ? [folder] : [];
			})
		);
	}

	/* One write a folder, said in one toast that names what stayed (`hideFoldersWith`). */
	#hide(ids: string[], wanted: boolean): Promise<unknown> {
		const set = async (each: string, hidden: boolean) => {
			await api.put(`/folders/${each}/vault`, { body: { vault: hidden } });
		};
		return setHidden(ids, wanted, {
			noun: 'folder',
			stays: vault.unlocked,
			set,
			setMany: hideFoldersWith(set, this.at)
		});
	}
}
