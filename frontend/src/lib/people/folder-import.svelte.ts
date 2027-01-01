/* LIVE: followed by lib/jobs/watch-download.svelte.ts (the task's row read again every two seconds until it ends) */
import { api, ApiError } from '$lib/api/client';
import { isFinished } from '$lib/jobs/queue.svelte';
import { DownloadWatch, sayWaiting } from '$lib/jobs/watch-download.svelte';
import type { components } from '$lib/api/schema';

const FOLDER_IMPORT = 'face_folder_import';

export const READING_THE_FOLDER = 'Loading the folder\u2026';

type Started = { job_id: string };
type JobRow = components['schemas']['JobView'];
type LeftOut = components['schemas']['FolderLeftOut'];

type ReportFold = { summary: string; files: string[] };

export async function importFolderByPath(path: string): Promise<string> {
	const started = await api.post<Started>('/faces/references/folder/path', { body: { path } });
	return started.job_id;
}

export async function importFolderFromDevice(files: File[]): Promise<string> {
	const form = new FormData();
	for (const file of files) {
		form.append('files', file, file.webkitRelativePath || file.name);
	}
	const started = await api.post<Started>('/faces/references/folder', { body: form });
	return started.job_id;
}

export function refusalOfImport(error: unknown): string {
	if (error instanceof ApiError && error.status === 409) {
		return 'Turn on facial recognition before you import a folder.';
	}
	if (error instanceof ApiError && error.status === 413) {
		return 'That folder is too large. Import it in smaller parts.';
	}
	if (error instanceof ApiError && error.status === 400 && error.detail) return error.detail;
	return "Sift couldn't import that folder. Try again.";
}

async function rowOf(jobId: string): Promise<JobRow | null> {
	const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
		query: { type: FOLDER_IMPORT, limit: 50 }
	});
	return page.jobs.find((one) => one.id === jobId) ?? null;
}

export function endedWith(row: Pick<JobRow, 'state' | 'note' | 'error'> | null): string {
	if (row === null) return 'The import finished. See which faces Sift added in Activity.';
	if (row.state === 'canceled') {
		return 'Import canceled. Sift keeps the faces it already imported.';
	}
	if (row.state === 'failed') return row.error || "The import couldn't finish.";
	return row.note || 'The import has finished.';
}

export function foldsOf(left: LeftOut): ReportFold[] {
	return left.left_out.map((one) => ({
		summary: `${one.files.length.toLocaleString('en-US')} ${one.words}`,
		files: one.files
	}));
}

async function foldsOfJob(jobId: string): Promise<ReportFold[]> {
	try {
		return foldsOf(await api.get<LeftOut>(`/faces/references/folder/${jobId}/left-out`));
	} catch {
		return [];
	}
}

class FolderImportWatch extends DownloadWatch {
	#last: string | null = null;
	succeeded = $state<boolean | null>(null);
	folds = $state<ReportFold[]>([]);

	constructor() {
		super(
			FOLDER_IMPORT,
			async () => {
				const row = this.#last ? await rowOf(this.#last).catch(() => null) : null;
				this.succeeded = row === null || (isFinished(row.state) && row.state === 'done');
				this.folds = row?.state === 'done' ? await foldsOfJob(row.id) : [];
				return endedWith(row);
			},
			'Sift lost track of the import. Check it in Activity.'
		);
	}

	override follow(jobId: string, state = 'queued'): void {
		this.#last = jobId;
		this.succeeded = null;
		this.folds = [];
		super.follow(jobId, state);
	}

	override get status(): string {
		if (this.waiting) return sayWaiting(this.position);
		return this.note ?? READING_THE_FOLDER;
	}
}

export const folderImport = new FolderImportWatch();
