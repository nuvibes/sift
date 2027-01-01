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

const notAsked = (root: Root) => root.reachable === null;

function answered(root: Root, heard: Root | undefined): Root {
	if (!heard) return root;
	const { reachable, presence, cannot_write } = heard;
	return { ...root, reachable, presence, cannot_write };
}

export class Library {
	roots = $state<Root[]>([]);
	hiddenLeftOut = $state(false);
	folders = $state<Folder[]>([]);
	canManage = $state(false);
	loading = $state(true);
	failed = $state<string | null>(null);
	busy = $state(false);

	tree = $derived<FolderNode[]>(buildTree(this.folders));

	async load(): Promise<void> {
		try {
			this.folders = (
				await api.get<components['schemas']['FoldersView']>('/library/folders')
			).folders;
			this.failed = null;
		} catch (error) {
			this.failed = messageOf(error);
			this.loading = false;
			return;
		}

		if (!session.isAdmin) {
			this.roots = [];
			this.hiddenLeftOut = false;
			this.canManage = false;
			this.loading = false;
			return;
		}

		try {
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
			this.canManage = true;
		} catch (error) {
			if (!(error instanceof ApiError && (error.status === 403 || error.status === 401))) {
				toasts.show(messageOf(error), { tone: 'error', failure: error });
			}
			this.roots = [];
			this.hiddenLeftOut = false;
			this.canManage = false;
		}
		this.loading = false;
	}

	async #hearShares(): Promise<void> {
		if (!session.isAdmin) return;
		try {
			const { roots } = await api.get<components['schemas']['RootsView']>('/library/roots');
			const now = new Map(roots.map((root) => [root.id, root]));
			this.roots = this.roots.map((root) => answered(root, now.get(root.id)));
		} catch {}
	}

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

	async addRoot(absPath: string): Promise<string | null> {
		this.busy = true;
		try {
			const made = await api.post<Root>('/library/roots', { body: { abs_path: absPath } });
			await this.load();
			await this.#saysReading(made.id, absPath);
			return null;
		} catch (error) {
			return refusalOf(error);
		} finally {
			this.busy = false;
		}
	}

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
		const called = absPath.split(/[\\/]/).filter(Boolean).pop() ?? absPath;
		const held = await heldFolder();
		toasts.show(held ?? ['Sift is reading ', this.named(rootId, called)], { tone: 'success' });
	}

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
			return refusalOf(error);
		} finally {
			this.busy = false;
		}
	}

	async createFolder(parentId: string, name: string): Promise<string | null> {
		return await this.write(() =>
			api.post('/library/folders', { body: { parent_id: parentId, name } })
		);
	}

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

	async deleteFolder(
		folderId: string
	): Promise<{ said: components['schemas']['FolderDeleted'] | null; refusal: string | null }> {
		this.busy = true;
		try {
			const said = await api.del<components['schemas']['FolderDeleted']>(`/folders/${folderId}`);
			await this.load();
			libraryChanges.changed();
			return { said, refusal: null };
		} catch (error) {
			return { said: null, refusal: refusalOf(error) };
		} finally {
			this.busy = false;
		}
	}

	private async write(send: () => Promise<unknown>): Promise<string | null> {
		this.busy = true;
		try {
			await send();
			await this.load();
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

	async rescanFolder(rootId: string | undefined, folderId: string, name: string): Promise<void> {
		if (!rootId) return;
		this.busy = true;
		try {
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

function asked(options: { scanOnly?: boolean }): { scan_only: boolean } | undefined {
	return options.scanOnly ? { scan_only: true } : undefined;
}

function messageOf(error: unknown): string {
	if (error instanceof ApiError) return error.message;
	return UNREACHABLE;
}

function refusalOf(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return messageOf(error);
}
