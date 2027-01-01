import { API_PREFIX, ApiError, api, type ApiPath } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { onRecord } from '$lib/shell/when';
import { toasts } from '$lib/shell/toasts.svelte';
import { DownloadWatch } from '$lib/jobs/watch-download.svelte';
import { COPY } from './Backup.search';
import type { components } from '$lib/api/schema';

/* LIVE: followed by lib/settings-ui/Backup.svelte (load and loadContents on the settings bell) */

export type ScheduleView = components['schemas']['ScheduleView'];

export const SAVING = 'backup';

export type UnmarkedBackup = components['schemas']['UnmarkedBackupView'];

type UnmarkedBackups = components['schemas']['UnmarkedBackupsView'];

const UNMARKED = '/backup/unmarked';
const KEPT = '/backup/kept';
const unmarkedOne = (name: string) => `/backup/unmarked/${encodeURIComponent(name)}` as ApiPath;

export type KeepingView = components['schemas']['KeepingView'];
export type KeptBackup = components['schemas']['KeptBackupView'];

type KeptFigures = Pick<
	components['schemas']['PruneRequest'],
	'daily' | 'weekly' | 'monthly' | 'keep'
>;
export type KeptFigure = keyof KeptFigures;

function onlyRaised(next: KeptFigures, saved: KeptFigures): boolean {
	return (Object.keys(next) as KeptFigure[]).every((key) => next[key] >= saved[key]);
}

export type RestoreResult = components['schemas']['RestoreResult'];

type SavedBackup = UnmarkedBackup & { folder: string };

const BACKUP_JOB = 'backup_run';

type BackupStarted = components['schemas']['BackupStarted'];
type JobsPage = components['schemas']['JobsPage'];

export const copyAddress = (name: string) =>
	`${API_PREFIX}/backup/saved/${encodeURIComponent(name)}`;

export type ContentsView = components['schemas']['ContentsView'];
export type ContentPart = components['schemas']['ContentPart'];

function refusal(error: unknown): string {
	return error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
}

export class Backup {
	keep = $state(1);
	daily = $state(7);
	weekly = $state(4);
	monthly = $state(6);
	pending = $state<KeptFigures | null>(null);
	preview = $state<KeepingView | null>(null);
	keeping = $state<KeepingView | null>(null);
	folder = $state('');
	unmarked = $state<UnmarkedBackup[]>([]);
	recycleBin = $state(false);
	besideSiftData = $state(true);
	parts = $state<ContentPart[]>([]);
	measuring = $state(false);

	listedIn = $state('');

	loaded = $state(false);
	loading = $state(false);
	busy = $state(false);
	readonly saving = new DownloadWatch(BACKUP_JOB, () => this.#saved(), COPY.now.lost);

	get exporting(): boolean {
		return this.saving.running;
	}
	working = $state<string | null>(null);
	problem = $state<string | null>(null);
	failure = $state<unknown>(null);
	done = $state<string | null>(null);
	saved = $state<SavedBackup | null>(null);

	arrive(): void {
		this.done = null;
		if (!this.exporting) this.saved = null;
		void this.saving.resume();
		void this.load();
		void this.loadContents();
		void this.loadUnmarked();
		this.dropPending();
	}

	async load(): Promise<void> {
		this.loading = true;
		this.problem = null;
		try {
			this.apply(await api.get<ScheduleView>('/backup/schedule'));
			this.loaded = true;
			await this.loadKeeping();
		} catch (error) {
			this.failure = error;
			if (this.loaded) this.problem = refusal(error);
		} finally {
			this.loading = false;
		}
	}

	async loadContents(): Promise<void> {
		try {
			const view = await api.get<ContentsView>('/backup/contents');
			this.parts = view.parts;
			this.measuring = view.measuring;
		} catch {
			this.measuring = false;
		}
	}

	async loadUnmarked(): Promise<void> {
		try {
			this.applyUnmarked(await api.get<UnmarkedBackups>(UNMARKED));
		} catch {}
	}

	async deleteUnmarked(name: string): Promise<void> {
		this.busy = true;
		this.problem = null;
		this.done = null;
		try {
			const binned = this.recycleBin;
			this.applyUnmarked(await api.del<UnmarkedBackups>(unmarkedOne(name)));
			this.done = binned ? `${name} is in the Recycle Bin.` : `${name} is deleted.`;
		} catch (error) {
			this.problem = refusal(error);
		} finally {
			this.busy = false;
		}
	}

	private applyUnmarked(view: UnmarkedBackups): void {
		this.unmarked = view.backups;
		this.recycleBin = view.recycle_bin;
		this.listedIn = view.folder ?? '';
	}

	private apply(view: ScheduleView): void {
		this.keep = view.keep;
		this.daily = view.daily;
		this.weekly = view.weekly;
		this.monthly = view.monthly;
		this.folder = view.folder;
		this.besideSiftData = view.beside_sift_data;
		this.working = view.working ?? null;
	}

	async exportNow(): Promise<void> {
		this.busy = true;
		this.problem = null;
		this.done = null;
		this.saved = null;
		try {
			const started = await api.post<BackupStarted>('/backup/export');
			this.saving.follow(started.job_id);
		} catch (error) {
			toasts.show(refusal(error), { tone: 'error', failure: error });
		} finally {
			this.busy = false;
		}
	}

	async #saved(): Promise<string> {
		const page = await api
			.get<JobsPage>('/jobs', { query: { type: BACKUP_JOB, limit: 1 } })
			.catch(() => null);
		const job = page?.jobs?.[0];
		await this.loadUnmarked();
		await this.loadKeeping();
		if (job?.state === 'failed') {
			toasts.show(job.error ?? job.note ?? UNREACHABLE, { tone: 'error' });
			return '';
		}
		if (job?.state !== 'done') return '';
		const made = this.unmarked.find((one) => one.saved && one.taken_at >= job.created_at);
		if (made) {
			this.saved = { ...made, folder: this.listedIn };
			toasts.show(`Saved a backup in ${this.listedIn}`);
		}
		return '';
	}

	copyOf(name: string): void {
		const anchor = document.createElement('a');
		anchor.href = copyAddress(name);
		anchor.download = name;
		anchor.click();
	}

	get figures(): KeptFigures {
		return { daily: this.daily, weekly: this.weekly, monthly: this.monthly, keep: this.keep };
	}

	async loadKeeping(): Promise<void> {
		try {
			this.keeping = await this.#ask(this.figures);
		} catch {}
	}

	#ask(figures: KeptFigures): Promise<KeepingView> {
		return api.get<KeepingView>(KEPT, { query: { ...figures } });
	}

	#asked = 0;

	async changeFigure(key: KeptFigure, value: number): Promise<void> {
		const next = { ...(this.pending ?? this.figures), [key]: value };
		if (onlyRaised(next, this.figures)) {
			this.dropPending();
			return this.saveRules(next);
		}
		this.pending = next;
		const asked = ++this.#asked;
		try {
			const view = await this.#ask(next);
			if (asked !== this.#asked) return;
			if (view.readable && view.going.length === 0) {
				this.dropPending();
				return this.saveRules(next);
			}
			this.preview = view;
		} catch (error) {
			if (asked !== this.#asked) return;
			this.dropPending();
			toasts.show(refusal(error), { tone: 'error', failure: error });
		}
	}

	dropPending(): void {
		this.#asked += 1;
		this.pending = null;
		this.preview = null;
	}

	async deleteListed(): Promise<void> {
		const figures = this.pending;
		const listed = this.preview;
		if (!figures || !listed) return;
		this.busy = true;
		this.problem = null;
		this.done = null;
		try {
			this.keeping = await api.post<KeepingView>(KEPT, {
				body: { ...figures, going: listed.going.map((one) => one.name) }
			});
			Object.assign(this, figures);
			this.dropPending();
			this.done = COPY.kept.deleted(
				listed.going.map((one) => onRecord(one.taken_at, { inline: true })),
				listed.going_bytes
			);
		} catch (error) {
			this.problem = refusal(error);
			await this.changeFigure('keep', figures.keep);
		} finally {
			this.busy = false;
		}
	}

	saveRules(change: Partial<KeptFigures> & { folder?: string }): Promise<void> {
		if (change.keep !== undefined) this.keep = change.keep;
		if (change.daily !== undefined) this.daily = change.daily;
		if (change.weekly !== undefined) this.weekly = change.weekly;
		if (change.monthly !== undefined) this.monthly = change.monthly;
		if (change.folder !== undefined) this.folder = change.folder;
		return this.saveSchedule();
	}

	#saves: Promise<void> = Promise.resolve();
	#waiting = 0;

	saveSchedule(): Promise<void> {
		const body = { ...this.figures, folder: this.folder };
		this.#waiting += 1;
		this.#saves = this.#saves.then(() => this.#put(body));
		return this.#saves;
	}

	async #put(body: KeptFigures & { folder: string }): Promise<void> {
		try {
			const stored = await api.put<ScheduleView>('/backup/schedule', { body });
			if (this.#waiting === 1) this.apply(stored);
			await this.loadUnmarked();
			await this.loadKeeping();
		} catch (error) {
			toasts.show(refusal(error), { tone: 'error', failure: error });
			try {
				this.apply(await api.get<ScheduleView>('/backup/schedule'));
			} catch {}
		} finally {
			this.#waiting -= 1;
		}
	}

	async restore(file: File): Promise<void> {
		this.busy = true;
		this.problem = null;
		this.done = null;
		try {
			const form = new FormData();
			form.append('file', file);
			const result = await api.post<RestoreResult>('/backup/restore', { body: form });
			this.done =
				`Restored from a backup taken ${onRecord(result.created_at, { inline: true })}. ` +
				'Scan your folders again to generate thumbnails and previews.';
			await this.load();
		} catch (error) {
			this.problem = refusal(error);
		} finally {
			this.busy = false;
		}
	}
}

export const backup = new Backup();

export type DuplicatePlan = components['schemas']['DuplicatePlan'];
export type DuplicateStarted = components['schemas']['DuplicateStarted'];

export const DUPLICATE_JOB = 'library_duplicate';

export function readDuplicatePlan(): Promise<DuplicatePlan> {
	return api.get<DuplicatePlan>('/libraries/duplicate');
}

export function startDuplicate(name: string, pictures: boolean): Promise<DuplicateStarted> {
	return api.post<DuplicateStarted>('/libraries/duplicate', { body: { name, pictures } });
}
