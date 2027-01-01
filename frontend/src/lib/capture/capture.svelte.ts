import { goto } from '$app/navigation';
import { api, ApiError, request, type ApiPath } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { readClipboard } from '$lib/shell/clipboard';
import { toasts } from '$lib/shell/toasts.svelte';
import { imports } from '$lib/library/imports.svelte';
import { filesSaid } from '$lib/entity/entity-counts';
import type { components } from '$lib/api/schema';

export interface Importing {
	id: string;
	name: string;
	toast?: number;
}

type Accepted = components['schemas']['CaptureAccepted'];

type Origin = 'drop' | 'paste';

const REFUSED_OPENS = "Sift didn't import the file.";

class Capture {
	imports = $state<Importing[]>([]);

	#left: string[] = [];

	#tasks: { done: () => void } | null = null;

	settled(id: string): void {
		const item = this.imports.find((one) => one.id === id);
		if (!item) return;
		const job = imports.page?.jobs.find((job) => job.id === id);
		const refused = job?.note?.startsWith(REFUSED_OPENS) ? job.note : null;
		const why = refused ?? (job?.state === 'failed' ? job.error : null);
		if (why || job?.note) {
			if (item.toast !== undefined) toasts.dismiss(item.toast);
			if (why) this.#left.push(why);
			else if (job?.note) toasts.show(job.note);
		}
		this.imports = this.imports.filter((item) => item.id !== id);
		if (this.imports.length === 0) {
			this.#tasks?.done();
			this.#tasks = null;
		}
		if (this.imports.length === 0 && this.#left.length > 0) this.#sayWhatWasLeft();
	}

	#sayWhatWasLeft(): void {
		const left = this.#left;
		this.#left = [];
		const held = left.every((why) => why.startsWith(REFUSED_OPENS));
		toasts.show(left.length === 1 ? left[0] : `Sift didn't import ${filesSaid(left.length)}`, {
			tone: 'error',
			action: held
				? { label: 'Open quarantine', run: () => void goto('/organize/quarantine') }
				: undefined
		});
	}

	async submitUrl(url: string, destFolderId: string | null = null): Promise<void> {
		try {
			await api.post<Accepted>('/capture/import/url', {
				body: { url, dest_folder_id: destFolderId }
			});
			toasts.show('Downloading\u2026', { icon: 'download' });
		} catch (error) {
			this._failed(error);
		}
	}

	async submitFile(file: File, destFolderId: string | null = null): Promise<void> {
		const form = new FormData();
		form.set('file', file);
		if (destFolderId) form.set('dest_folder_id', destFolderId);
		await this._send('/capture/import/file', form, file.name);
	}

	async handleDrop(data: DataTransfer, destFolderId: string | null = null): Promise<void> {
		const url = (data.getData('text/uri-list') || data.getData('text/plain')).trim();
		const files = [...data.files];

		if (files.length > 1) {
			for (const file of files) await this._clipboard('drop', destFolderId, { file });
			return;
		}
		await this._clipboard('drop', destFolderId, { url: url || undefined, file: files[0] });
	}

	async handlePaste(data: DataTransfer, destFolderId: string | null = null): Promise<void> {
		const url = (data.getData('text/uri-list') || data.getData('text/plain')).trim();
		const files = [...data.files];
		if (!url && files.length === 0) return;
		await this._clipboard('paste', destFolderId, { url: url || undefined, file: files[0] });
	}

	async pasteFromClipboard(destFolderId: string | null = null): Promise<void> {
		const { text, file } = await readClipboard();
		if (!text && file === null) {
			toasts.show("Your clipboard doesn't contain anything you can add to Sift");
			return;
		}
		await this._clipboard('paste', destFolderId, {
			url: text || undefined,
			file: file ?? undefined
		});
	}

	private async _clipboard(
		origin: Origin,
		destFolderId: string | null,
		item: { url?: string; file?: File }
	): Promise<void> {
		if (!item.url && !item.file) return;
		const form = new FormData();
		form.set('origin', origin);
		if (item.url) form.set('url', item.url);
		if (item.file) form.set('file', item.file);
		if (destFolderId) form.set('dest_folder_id', destFolderId);
		await this._send('/capture/import/clipboard', form, item.file?.name ?? 'the link');
	}

	private async _send(path: ApiPath, form: FormData, name: string): Promise<void> {
		try {
			const accepted = await request<Accepted>('POST', path, { body: form });
			if (accepted.download_id) {
				toasts.show('Downloading\u2026', { icon: 'download' });
			} else if (accepted.job_id) {
				const toast = toasts.show(`Importing ${name}\u2026`);
				this.imports = [...this.imports, { id: accepted.job_id, name, toast }];
				this.#tasks ??= imports.drawsTasks();
			}
		} catch (error) {
			this._failed(error);
		}
	}

	private _failed(error: unknown): void {
		const message = error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
		toasts.show(message, { tone: 'error' });
	}
}

export const capture = new Capture();
