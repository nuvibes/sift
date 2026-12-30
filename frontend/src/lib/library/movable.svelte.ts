/* Where files can be moved to. Moving is offered only where it could succeed. */

import { api, ApiError } from '$lib/api/client';
import { libraryChanges, WalkingPace } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import type { FoldersRead } from '$lib/library/destinations.svelte';
import { writableFolders } from '$lib/library/writable-folders';

type MovableFolder = Pick<components['schemas']['FolderView'], 'id' | 'name'> & { path: string };

type FolderRow = Pick<
	components['schemas']['FolderView'],
	'id' | 'root_id' | 'parent_id' | 'name' | 'rel_path'
>;

type RootRow = Pick<components['schemas']['RootView'], 'id' | 'name'>;

class Movable {
	folders = $state<MovableFolder[]>([]);
	loaded = $state(false);
	#read = $state<FoldersRead>('unread');
	#pending: Promise<void> | null = null;
	#heard: Promise<void> = Promise.resolve();

	/** An empty list means no folder only once read: a failed read is not "no folder". */
	get foldersRead(): FoldersRead {
		return this.#read;
	}

	/** Whether there is anywhere to move a file to at all. */
	get possible(): boolean {
		return this.folders.length > 0;
	}

	/** Settles once every share has said whether Sift may write in it: a folder that may not be
	 * written in leaves the list then. */
	get heard(): Promise<void> {
		return this.#heard;
	}

	/** Ask once; a second ask waits for the read under way. */
	ensure(): Promise<void> {
		if (this.loaded) return Promise.resolve();
		this.#pending ??= this.#ask().finally(() => (this.#pending = null));
		return this.#pending;
	}

	async #ask(): Promise<void> {
		try {
			const { roots } = await api.get<components['schemas']['RootsView']>('/library/roots', {
				query: { wait: false }
			});
			const named = new Map(roots.map((root) => [root.id, root.name]));
			const { heard } = await writableFolders((folders) => {
				this.folders = folders
					.map((folder) => ({
						id: folder.id,
						name: folder.name,
						// The root's name in front of the path within it, because a path on its own
						// says nothing about which of somebody's libraries it is in.
						path: [named.get(folder.root_id), folder.rel_path].filter(Boolean).join('/')
					}))
					.sort((one, other) => one.path.localeCompare(other.path));
			});
			this.#heard = heard;
			this.loaded = true;
			this.#read = 'read';
		} catch (error) {
			this.folders = [];
			const refused = error instanceof ApiError && (error.status === 401 || error.status === 403);
			this.#read = refused ? 'read' : 'failed';
		}
	}

	/** Forget what was read, so a folder added or handed over is picked up on the next ask. */
	forget(): void {
		this.loaded = false;
		this.folders = [];
		this.#read = 'unread';
	}
}

export const movable = new Movable();

/* A folder added, removed or handed over is said on the library bell, heard at a walking pace. */
libraryChanges.subscribe(
	new WalkingPace(() => {
		if (!movable.loaded) return;
		// Not `forget`: the list on screen stays until the new one lands, rather than flashing empty.
		movable.loaded = false;
		return movable.ensure();
	})
);
