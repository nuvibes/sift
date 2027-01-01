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

	get foldersRead(): FoldersRead {
		return this.#read;
	}

	get possible(): boolean {
		return this.folders.length > 0;
	}

	get heard(): Promise<void> {
		return this.#heard;
	}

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

	forget(): void {
		this.loaded = false;
		this.folders = [];
		this.#read = 'unread';
	}
}

export const movable = new Movable();

libraryChanges.subscribe(
	new WalkingPace(() => {
		if (!movable.loaded) return;
		movable.loaded = false;
		return movable.ensure();
	})
);
