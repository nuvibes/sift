// SPDX-License-Identifier: AGPL-3.0-or-later

import { api, ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { thing } from '$lib/components/common/toast-pieces';
import {
	libraryChanges,
	settingChanges,
	WalkingPace,
	whenChanged
} from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import { disambiguate, recentFirst } from '$lib/library/folder-names';
import { writableFolders } from '$lib/library/writable-folders';
import { recentFolders, RECENT_FOLDERS_KEPT } from '$lib/shell/interface-state.svelte';

type Folder = Pick<components['schemas']['FolderView'], 'id' | 'name' | 'rel_path'>;
type SiteOptions = components['schemas']['SiteOptionsResponse'];

const EVERYTHING = '*default*';

const stored = $state<{ folderId: string | null | undefined; sites: string[] }>({
	folderId: undefined,
	sites: []
});

export async function saveDownloadFolder(
	folderId: string | null,
	name?: string,
	added = false
): Promise<boolean> {
	try {
		const row = (await api.get<SiteOptions>('/site-options')).default;
		await api.put(`/site-options/${encodeURIComponent(EVERYTHING)}`, {
			body: { naming: row.naming, dest_folder_id: folderId, downloader: row.downloader ?? null }
		});
	} catch (error) {
		const said = error instanceof ApiError ? (error.detail ?? error.message) : null;
		toasts.show(said ?? "Sift couldn't change your download folder", {
			tone: 'error',
			failure: error
		});
		return false;
	}
	stored.folderId = folderId;
	if (folderId) {
		toasts.show(
			[
				'Sift will save downloads to ',
				thing('folder', folderId, name ?? 'the folder you chose'),
				...(added ? [', which is now a library folder'] : [])
			],
			{
				tone: 'success'
			}
		);
	}
	return true;
}

export const NO_DOWNLOAD_FOLDER = 'Not set. Choose a folder for each download.';

export const FOLDERS_UNREAD = "Sift couldn't load your folders. Try again in a moment.";

interface DestinationOption {
	value: string;
	label: string;
	detail?: string;
}

export type FoldersRead = 'unread' | 'read' | 'failed';

export class Destinations {
	folders = $state<Folder[]>([]);
	#read = $state<FoldersRead>('unread');

	get foldersRead(): FoldersRead {
		return this.#read;
	}

	get defaultFolderId(): string | null | undefined {
		return stored.folderId;
	}

	#loaded = false;

	readonly placed = $derived(
		disambiguate(
			this.folders.map((folder) => ({
				value: folder.id,
				label: folder.name,
				path: folder.rel_path || folder.name
			}))
		)
	);

	readonly defaultOption = $derived.by((): DestinationOption => {
		if (this.defaultFolderId === null) {
			return { value: '', label: NO_DOWNLOAD_FOLDER };
		}
		const named = this.placed.find((one) => one.value === this.defaultFolderId);
		if (!named) return { value: '', label: 'Download folder' };
		return { value: '', label: `${named.label} (default)`, detail: named.detail };
	});

	readonly options = $derived<DestinationOption[]>([
		this.defaultOption,
		...recentFirst(this.placed, recentFolders(), RECENT_FOLDERS_KEPT)
	]);

	follow(): void {
		const again = new WalkingPace(() => {
			if (!this.#loaded) return;
			this.#loaded = false;
			return this.load();
		});
		whenChanged(libraryChanges, again);
		whenChanged(settingChanges, again);
	}

	async load(): Promise<void> {
		if (this.#loaded) return;
		this.#loaded = true;
		try {
			await writableFolders((folders) => (this.folders = folders));
			this.#read = 'read';
		} catch {
			this.#loaded = false;
			this.#read = 'failed';
		}
		await this.#loadDefault();
	}

	async #loadDefault(): Promise<void> {
		try {
			const answer = await api.get<SiteOptions>('/site-options');
			stored.folderId = answer.default.dest_folder_id ?? null;
			stored.sites = answer.sites.filter((site) => site.dest_folder_id).map((site) => site.scope);
		} catch {
			stored.folderId = undefined;
			stored.sites = [];
		}
	}

	makeDefault(folderId: string): Promise<boolean> {
		return saveDownloadFolder(folderId, this.placed.find((one) => one.value === folderId)?.label);
	}

	get sitesWithAFolder(): string[] {
		return stored.sites;
	}

	hasNowhereFor(chosen: string, siteKeys: readonly string[], unrecognized: boolean): boolean {
		if (chosen !== '' || this.defaultFolderId !== null) return false;
		if (unrecognized) return true;
		return siteKeys.some((key) => !this.sitesWithAFolder.includes(key));
	}
}
