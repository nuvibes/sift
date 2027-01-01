import { recorded } from '$lib/library/changes.svelte';
import { overFiles, type Files, type FilesWritten } from '$lib/library/bulk';
import type { FilesAdded } from '$lib/library/files-added';
import { Reads } from '$lib/grid/reads';
import { api } from '$lib/api/client';
import { PICK_PAGE } from '$lib/search/frequent.svelte';
import type { components } from '$lib/api/schema';

export type PhotoSet = components['schemas']['PhotoSetSummary'];

const ENOUGH_TO_CHOOSE_FROM = 200;

function byName(one: PhotoSet, other: PhotoSet): number {
	return one.name.localeCompare(other.name);
}

class PhotoSets {
	items = $state<PhotoSet[]>([]);
	loading = $state(false);
	failed = $state(false);
	loaded = $state(false);

	#reads = new Reads();

	forget(): void {
		this.items = [];
		this.loaded = false;
		this.loading = false;
		this.#reads.begin();
	}

	async load(): Promise<void> {
		const reading = this.#reads.begin();
		this.loading = true;
		this.failed = false;
		try {
			await reading.settle(
				() =>
					api.get<components['schemas']['PhotoSetList']>('/photo-sets', {
						query: { limit: ENOUGH_TO_CHOOSE_FROM, offset: 0 }
					}),
				(page) => {
					this.items = [...page.items].sort(byName);
					this.loaded = true;
				}
			);
		} catch {
			if (!reading.latest()) return;
			this.failed = true;
		} finally {
			if (reading.latest()) this.loading = false;
		}
	}

	async choices(prefix = '', limit = PICK_PAGE): Promise<{ items: PhotoSet[]; total: number }> {
		const page = await api.get<components['schemas']['PhotoSetList']>('/photo-sets', {
			query: { prefix, limit, offset: 0, sort: 'name_az' }
		});
		const named = page.items.filter((one) => !one.locked);
		return { items: named, total: page.total - (page.items.length - named.length) };
	}

	async create(name: string): Promise<PhotoSet> {
		const created = await api.post<PhotoSet>('/photo-sets', { body: { name } });
		this.#reads.wrote();
		this.items = [...this.items, created].sort(byName);
		return created;
	}

	async add(id: string, files: Files): Promise<FilesWritten> {
		const done = await overFiles(files, (asked) =>
			api.post<FilesAdded>(`/photo-sets/${encodeURIComponent(id)}/items`, {
				body: asked
			})
		);
		recorded.changed();
		return done;
	}

	async remove(id: string, files: Files): Promise<FilesWritten> {
		const done = await overFiles(files, (asked) =>
			api.post<FilesWritten>(`/photo-sets/${encodeURIComponent(id)}/items`, {
				query: { remove: true },
				body: asked
			})
		);
		recorded.changed();
		return done;
	}
}

export const photoSets = new PhotoSets();
