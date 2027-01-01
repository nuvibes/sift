// SPDX-License-Identifier: AGPL-3.0-or-later

import { Selection } from '$lib/components/common/selection.svelte';
import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
import { thing } from '$lib/components/common/toast-pieces';
import type { Verb } from '$lib/components/common/verbs';
import { session } from '$lib/shell/session.svelte';
import { vault } from '$lib/shell/vault.svelte';
import { setFolderVault, setHidden } from './hiding';
import { askForFolders, pickedFolderVerbs } from './folder-verbs';
import { swapVerb } from './browse-folder-verbs';
import { createSetVerb, createSetsFrom, type Zip } from './folder-photo-sets';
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
	folder: (id: string) => Folder | undefined;
	zip: (id: string) => Zip | undefined;
	drawn: () => string[];
	share: (folders: Folder[]) => void;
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

	targets(id: string): string[] {
		return actsOn(this.selection, id, this.#around.drawn());
	}

	verbs(ids: string[]): Verb[] {
		const zips = ids.flatMap((id) => this.#around.zip(id) ?? []);
		if (zips.length > 0) {
			if (!session.isAdmin) return [];
			const folders = ids.filter((id) => this.#around.zip(id) === undefined);
			return [createSetVerb(() => this.#settled(createSetsFrom(folders, () => undefined, zips)))];
		}
		const every = (has: (folder: Folder) => boolean) =>
			ids.length > 0 &&
			ids.every((id) => {
				const folder = this.#around.folder(id);
				return folder !== undefined && has(folder);
			});
		const settled = (pressed: Promise<unknown>) => this.#settled(pressed);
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
				ask: (on) => askForFolders(on.flatMap((id) => this.#around.folder(id) ?? [])),
				keepLocal: (on, kept) => settled(keepFoldersLocal(on, kept, this.at)),
				keepFromSwaps: (on, kept) => settled(keepFoldersFromSwaps(on, kept, this.at))
			}
		});
		if (!session.isAdmin) return rows;
		const inSwap = ids.every((id) => swapMode.has('folder', id));
		const create = createSetVerb(() => settled(createSetsFrom(ids, () => undefined)));
		return [create, ...rows, swapVerb(inSwap, () => this.swap(ids))];
	}

	#settled(pressed: Promise<unknown>): void {
		void pressed.then(() => {
			this.selection.clear();
			return this.#around.reload();
		});
	}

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

	#hide(ids: string[], wanted: boolean): Promise<unknown> {
		return setHidden(ids, wanted, {
			noun: 'folder',
			named: (id) => thing('folder', id, this.at.nameOf(id)),
			stays: vault.unlocked,
			set: setFolderVault,
			setMany: hideFoldersWith(setFolderVault, this.at)
		});
	}
}
