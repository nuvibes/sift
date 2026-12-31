/* What the Library screen knows, and how it asks the server for it. */

import { UNREACHABLE } from '$lib/shell/unreachable';
import { api, ApiError, request } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { heldFolder } from '$lib/shell/toasts-benchmark.svelte';
import { session } from '$lib/shell/session.svelte';
import { libraryChanges } from './changes.svelte';
import { buildTree, type Folder, type FolderNode } from './tree';
import type { components } from '$lib/api/schema';

export type Root = components['schemas']['RootView'];

export type FolderDetail = components['schemas']['FolderDetail'];

/** A row whose share was not asked whether it answers (`wait` left out of the reading). */
const notAsked = (root: Root) => root.reachable === null;

/** A row with what another reading of it heard from its share. */
function answered(root: Root, heard: Root | undefined): Root {
	if (!heard) return root;
	const { reachable, presence, cannot_write } = heard;
	return { ...root, reachable, presence, cannot_write };
}

export class Library {
	roots = $state<Root[]>([]);
	/** Whether a folder in Hidden is not among them, Hidden being locked. */
	hiddenLeftOut = $state(false);
	folders = $state<Folder[]>([]);
	/** Whether the server answered when this asked for the roots. */
	canManage = $state(false);
	loading = $state(true);
	/** Set when the whole screen could not load. A screen with no data and no explanation is worse. */
	failed = $state<string | null>(null);
	busy = $state(false);

	tree = $derived<FolderNode[]>(buildTree(this.folders));

	async load(): Promise<void> {
		/* `loading` is true until the first answer and never again, which is not the same as "a
		 * request is in flight": this screen re-reads on every library announcement. */
		try {
			// The tree first: a guest may have it and may not have the roots, and the tree is the
			// part of this screen they are here for.
			this.folders = (
				await api.get<components['schemas']['FoldersView']>('/library/folders')
			).folders;
			this.failed = null;
		} catch (error) {
			this.failed = messageOf(error);
			this.loading = false;
			return;
		}

		/* THE ROOTS ARE AN ADMIN'S QUESTION, SO ONLY AN ADMIN ASKS IT. */
		if (!session.isAdmin) {
			this.roots = [];
			this.hiddenLeftOut = false;
			this.canManage = false;
			this.loading = false;
			return;
		}

		try {
			// The list first: whether each share answers can take seconds to learn, so it comes after.
			const listed = await api.get<components['schemas']['RootsView']>('/library/roots', {
				query: { wait: false }
			});
			const { roots } = listed;
			this.hiddenLeftOut = listed.hidden_left_out === true;
			const before = new Map(this.roots.map((root) => [root.id, root]));
			this.roots = roots.map((root) =>
				notAsked(root) ? answered(root, before.get(root.id)) : root
			);
			if (roots.some(notAsked)) void this.#hearShares();
			// Answered, so this account may manage the library.
			this.canManage = true;
		} catch (error) {
			// A refusal here is an account whose role changed after the session was read (an admin
			// made a guest in another tab): not a failure of this screen, they get the tree and the
			// settings simply are not theirs.
			if (!(error instanceof ApiError && (error.status === 403 || error.status === 401))) {
				toasts.show(messageOf(error), { tone: 'error', failure: error });
			}
			this.roots = [];
			this.hiddenLeftOut = false;
			this.canManage = false;
		}
		this.loading = false;
	}

	/** Whether each share answers, put on the rows once known. */
	async #hearShares(): Promise<void> {
		if (!session.isAdmin) return;
		try {
			const { roots } = await api.get<components['schemas']['RootsView']>('/library/roots');
			const now = new Map(roots.map((root) => [root.id, root]));
			this.roots = this.roots.map((root) => answered(root, now.get(root.id)));
		} catch {
			// The rows keep what they say; the next reading of the list asks again.
		}
	}

	/** A library folder named as the way to its files, or its name before its folder is read. */
	named(rootId: string, name: string): ToastPiece | string {
		const top = this.folders.find((one) => one.root_id === rootId && one.parent_id === null);
		return top ? thing('folder', top.id, name) : name;
	}

	folder(id: string): Folder | undefined {
		return this.folders.find((each) => each.id === id);
	}

	async detail(id: string): Promise<FolderDetail | null> {
		try {
			return await api.get<FolderDetail>(`/library/folders/${id}`);
		} catch {
			return null;
		}
	}

	/** Point Sift at a folder, read from now on. */
	async addRoot(absPath: string): Promise<string | null> {
		this.busy = true;
		try {
			const made = await api.post<Root>('/library/roots', { body: { abs_path: absPath } });
			await this.load();
			await this.#saysReading(made.id, absPath);
			return null;
		} catch (error) {
			// Handed back rather than toasted: every refusal here is about the folder somebody just
			// typed, so it belongs under the box they typed it in, where they can fix it.
			return refusalOf(error);
		} finally {
			this.busy = false;
		}
	}

	/** Point Sift at a folder without reading it yet, for what is set on it first: its id, or the
	 * sentence that refused it. `readRoot` then reads it. */
	async addRootUnread(absPath: string): Promise<{ id: string } | { refusal: string }> {
		this.busy = true;
		try {
			const body = { abs_path: absPath, scan: false };
			const made = await api.post<Root>('/library/roots', { body });
			await this.load();
			return { id: made.id };
		} catch (error) {
			return { refusal: refusalOf(error) };
		} finally {
			this.busy = false;
		}
	}

	/** Read a folder `addRootUnread` added. */
	async readRoot(rootId: string, absPath: string): Promise<void> {
		this.busy = true;
		try {
			await api.post(`/library/roots/${rootId}/rescan`);
			await this.load();
			await this.#saysReading(rootId, absPath);
		} catch (error) {
			toasts.show(messageOf(error), { tone: 'error', failure: error });
		} finally {
			this.busy = false;
		}
	}

	async #saysReading(rootId: string, absPath: string): Promise<void> {
		/* What the folder is called on disk, which is the only name it has. */
		const called = absPath.split(/[\\/]/).filter(Boolean).pop() ?? absPath;
		/* WHAT IS TRUE OF THE FIRST FOLDER ON A DEVICE NEVER MEASURED: nothing of it is
		   read until the benchmark it queued has settled, so "Sift is reading" would promise
		   work that is minutes away. */
		const held = await heldFolder();
		toasts.show(held ?? ['Sift is reading ', this.named(rootId, called)], { tone: 'success' });
	}

	/** Tell Sift where a library folder is now, after it was moved or renamed outside Sift. */
	async moved(root: Root, absPath: string): Promise<string | null> {
		this.busy = true;
		try {
			await api.post(`/library/roots/${root.id}/moved`, { body: { abs_path: absPath } });
			await this.load();
			toasts.show(['Sift is reading ', this.named(root.id, root.name), ' at its new location'], {
				tone: 'success'
			});
			return null;
		} catch (error) {
			// Handed back rather than toasted: every refusal here is about the folder somebody just
			// chose, so it belongs under the picker they chose it in.
			return refusalOf(error);
		} finally {
			this.busy = false;
		}
	}

	/** Make a folder inside a library, on the disk and in the tree together. */
	async createFolder(parentId: string, name: string): Promise<string | null> {
		return await this.write(() =>
			api.post('/library/folders', { body: { parent_id: parentId, name } })
		);
	}

	/** Rename a folder, move it, or both. One act on the disk and one rewrite of the rows. */
	async renameFolder(folderId: string, name: string): Promise<string | null> {
		return await this.write(() =>
			request('PATCH', `/library/folders/${folderId}`, { body: { name } })
		);
	}

	async moveFolder(folderId: string, parentId: string): Promise<string | null> {
		return await this.write(() =>
			request('PATCH', `/library/folders/${folderId}`, { body: { parent_id: parentId } })
		);
	}

	/** Delete a folder from the disk, with every file Sift indexed under it. */
	async deleteFolder(
		folderId: string
	): Promise<{ said: components['schemas']['FolderDeleted'] | null; refusal: string | null }> {
		this.busy = true;
		try {
			const said = await api.del<components['schemas']['FolderDeleted']>(`/folders/${folderId}`);
			await this.load();
			// The wall behind this has to lose the folder's tiles, and nothing else would tell it to.
			libraryChanges.changed();
			return { said, refusal: null };
		} catch (error) {
			return { said: null, refusal: refusalOf(error) };
		} finally {
			this.busy = false;
		}
	}

	/** One shape for the three writes above: do it, re-read, and hand back the server's own
	 * words. */
	private async write(send: () => Promise<unknown>): Promise<string | null> {
		this.busy = true;
		try {
			await send();
			await this.load();
			// The grid behind this has to lose or gain the folder's tiles, and nothing else would
			// tell it to: rearranging a folder enqueues no job.
			libraryChanges.changed();
			return null;
		} catch (error) {
			return refusalOf(error);
		} finally {
			this.busy = false;
		}
	}

	async removeRoot(root: Root): Promise<void> {
		this.busy = true;
		try {
			await api.del(`/library/roots/${root.id}`);
			await this.load();
			// The grid on the page behind this one has to lose the removed folder's tiles, and
			// nothing else would tell it to: a removal enqueues no job the way adding one does.
			libraryChanges.changed();
			toasts.show(`Removed ${root.name} from Sift. The files are still on your disk.`, {
				tone: 'success'
			});
		} catch (error) {
			toasts.show(messageOf(error), { tone: 'error', failure: error });
		} finally {
			this.busy = false;
		}
	}

	/** Walk one folder again, rather than the whole root it is in. */
	async rescanFolder(rootId: string | undefined, folderId: string, name: string): Promise<void> {
		if (!rootId) return;
		this.busy = true;
		try {
			/* Reading and nothing after it, like every other Scan: see `rescan` below. */
			await api.post(`/library/roots/${rootId}/rescan`, {
				query: { folder_id: folderId, scan_only: true }
			});
			toasts.show(['Checking ', thing('folder', folderId, name), ' for new files'], {
				tone: 'info'
			});
		} catch (error) {
			toasts.show(messageOf(error), { tone: 'error', failure: error });
		} finally {
			this.busy = false;
		}
	}

	/* There is no whole-library rescan here. */

	/** `scanOnly` asks for the READING and nothing after it. */
	async rescan(root: Root, options: { scanOnly?: boolean } = {}): Promise<void> {
		this.busy = true;
		try {
			await api.post(`/library/roots/${root.id}/rescan`, { query: asked(options) });
			toasts.show(['Checking ', this.named(root.id, root.name), ' for new files'], {
				tone: 'info'
			});
		} catch (error) {
			toasts.show(messageOf(error), { tone: 'error', failure: error });
		} finally {
			this.busy = false;
		}
	}
}

/** `scan_only` as a query, and left OUT rather than sent false. */
function asked(options: { scanOnly?: boolean }): { scan_only: boolean } | undefined {
	return options.scanOnly ? { scan_only: true } : undefined;
}

function messageOf(error: unknown): string {
	if (error instanceof ApiError) return error.message;
	return UNREACHABLE;
}

/** A refusal in the server's words where it has any, and the client's otherwise. */
function refusalOf(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return messageOf(error);
}
