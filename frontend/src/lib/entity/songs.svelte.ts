import { recorded } from '$lib/library/changes.svelte';
import { overFiles, type Files, type FilesWritten } from '$lib/library/bulk';
import type { FilesAdded } from '$lib/library/files-added';
import { api } from '$lib/api/client';
import { PICK_PAGE } from '$lib/search/frequent.svelte';
import type { components } from '$lib/api/schema';

export type Song = components['schemas']['SongSummary'];

class Songs {
	async choices(prefix = '', limit = PICK_PAGE): Promise<{ items: Song[]; total: number }> {
		const page = await api.get<components['schemas']['SongList']>('/songs', {
			query: { prefix, anywhere: 'true', limit, offset: 0, sort: 'name_az' }
		});
		const named = page.items.filter((one) => !one.locked);
		return { items: named, total: page.total - (page.items.length - named.length) };
	}

	async one(id: string): Promise<Song> {
		return api.get<Song>(`/songs/${encodeURIComponent(id)}`);
	}

	async several(ids: string[]): Promise<Song[]> {
		return Promise.all(ids.map((id) => this.one(id)));
	}

	async create(name: string): Promise<Song> {
		return api.post<Song>('/songs', { body: { name } });
	}

	async add(id: string, files: Files): Promise<FilesWritten> {
		const done = await overFiles(files, (asked) =>
			api.post<FilesAdded>(`/songs/${encodeURIComponent(id)}/files`, {
				body: asked
			})
		);
		recorded.changed();
		return done;
	}

	async remove(id: string, files: Files): Promise<FilesWritten> {
		const done = await overFiles(files, (asked) =>
			api.post<FilesWritten>(`/songs/${encodeURIComponent(id)}/files`, {
				query: { remove: true },
				body: asked
			})
		);
		recorded.changed();
		return done;
	}
}

export const songs = new Songs();
