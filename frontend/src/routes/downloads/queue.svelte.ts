import { counted } from '$lib/entity/entity-counts';
import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { SITE_ORDER, SORT_OPTIONS } from '$lib/grid/sort-state.svelte';
import type { components } from '$lib/api/schema';
import { toasts } from '$lib/shell/toasts.svelte';

/* LIVE: followed by routes/downloads/+page.svelte (refresh on the downloads bell) */

export type DownloadProgress = components['schemas']['DownloadProgress'];

export type DownloadItem = components['schemas']['DownloadItem'];

export type QueueSummary = components['schemas']['QueueSummary'];

export type PastedLinks = components['schemas']['PastedLinks'];

export interface PasteChoices {
	dest?: string;
	remember?: boolean | null;
}

function choiceBody(choices: PasteChoices): Record<string, unknown> {
	return {
		dest_folder_id: choices.dest || null,
		remember: choices.remember ?? null
	};
}

function said(answer: PastedLinks): string | undefined {
	const notes: string[] = [];
	if (answer.refused.length > 0) {
		notes.push(`These aren't valid links: ${answer.refused.map((one) => one.url).join(', ')}`);
	}
	if (answer.left_over.length > 0) {
		notes.push(
			answer.left_over.length === 1
				? `${answer.left_over[0]} didn't fit and is still in the box`
				: `${counted(answer.left_over.length)} links didn't fit and are still in the box`
		);
	}
	if (notes.length === 0) return undefined;
	return `${counted(answer.queued)} queued. ${notes.join('. ')}.`;
}

export function lines(text: string): string[] {
	return text
		.split(/[\r\n]+/)
		.map((one) => one.trim())
		.filter((one) => one.length > 0);
}

export type RepeatedLink = components['schemas']['RepeatedLink'];

type DownloadsPage = components['schemas']['DownloadsPage'];

export type BulkPreview = components['schemas']['BulkPreview'];

const NOT_ALLOWED = "Only admins can change downloads, and you aren't signed in as one.";

const ACTIVE = new Set(['queued', 'running', 'blocked', 'paused']);

export type QueueFilter = 'all' | 'active' | 'needs' | 'done' | 'failed';

export const FILTERS: readonly QueueFilter[] = ['all', 'active', 'needs', 'done', 'failed'];

const QUEUE_SORT_KEYS = [
	'newest',
	'oldest',
	'name_az',
	'name_za',
	'largest',
	'smallest',
	'site'
] as const;

export type QueueSort = (typeof QUEUE_SORT_KEYS)[number];

function shared(key: QueueSort): { value: QueueSort; label: string } {
	const found = [...SORT_OPTIONS, SITE_ORDER].find((option) => option.value === key);
	if (!found) throw new Error(`no sort option is spelled ${key}`);
	return { value: key, label: found.label };
}

export const SORTS: readonly { value: QueueSort; label: string }[] = QUEUE_SORT_KEYS.map(shared);

const FORMER_KEYS: Readonly<Record<string, QueueSort>> = { name: 'name_az', size: 'largest' };

export function queueSortFrom(value: string | null): QueueSort {
	if (value === null) return 'newest';
	return SORTS.find((one) => one.value === value)?.value ?? FORMER_KEYS[value] ?? 'newest';
}

export const PAGE = 50;

type DestinationWord = 'Saving to' | 'Saved to' | 'Save to';

const LANDED = new Set(['done', 'duplicate']);

export function destinationWord(status: string): DestinationWord {
	if (status === 'running') return 'Saving to';
	if (LANDED.has(status)) return 'Saved to';
	return 'Save to';
}

export function needsYou(item: DownloadItem): boolean {
	return item.status === 'blocked' || item.status === 'failed';
}

export function canGoFirst(item: DownloadItem): boolean {
	return item.status === 'queued';
}

export function canCancel(item: DownloadItem): boolean {
	return ACTIVE.has(item.status);
}

export function canPause(item: DownloadItem): boolean {
	return item.status === 'running' || item.status === 'queued';
}

export function canResume(item: DownloadItem): boolean {
	return item.status === 'paused';
}

export function canRetry(item: DownloadItem): boolean {
	return ['failed', 'canceled', 'quarantined'].includes(item.status);
}

export function canRemove(item: DownloadItem): boolean {
	return !ACTIVE.has(item.status);
}

function describe(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return "Couldn't reach Sift. Check that it's still running.";
}

type DownloadVerb =
	`/downloads/${string}/${'cancel' | 'anyway' | 'retry' | 'first' | 'pause' | 'resume' | 'remove' | 'restore'}`;

export class DownloadQueue {
	items = $state<DownloadItem[]>([]);
	total = $state(0);
	loaded = $state(false);
	summary = $state<QueueSummary | null | undefined>(null);
	problem = $state<string | null>(null);
	refused = $state(false);
	submitError = $state<string | undefined>(undefined);
	repeated = $state.raw<readonly RepeatedLink[]>([]);
	busy = $state(false);

	search = $state('');

	filter = $state<QueueFilter>('all');

	siteNames = $state<string[]>([]);

	sort = $state<QueueSort>('newest');

	offset = $state(0);

	matched = $state(0);

	counts = $state<Record<string, number>>({});

	get inSites(): number {
		return this.tabs[0].count;
	}

	get tabs(): { id: QueueFilter; label: string; count: number }[] {
		const whole = Object.keys(this.counts).length > 0 ? this.counts : this.summary?.by_state;
		const of = (each: (item: DownloadItem) => boolean) => this.items.filter(each).length;
		const many = (...states: string[]) =>
			states.reduce((sum, state) => sum + (whole?.[state] ?? 0), 0);
		if (whole && Object.keys(whole).length > 0) {
			return [
				{ id: 'all', label: 'All', count: many(...Object.keys(whole)) },
				{ id: 'active', label: 'In progress', count: many(...ACTIVE) },
				{ id: 'needs', label: 'Needs you', count: many('blocked', 'failed') },
				{ id: 'done', label: 'Done', count: many('done') },
				{ id: 'failed', label: 'Failed', count: many('failed') }
			];
		}
		return [
			{ id: 'all', label: 'All', count: this.items.length },
			{ id: 'active', label: 'In progress', count: of((item) => ACTIVE.has(item.status)) },
			{ id: 'needs', label: 'Needs you', count: of(needsYou) },
			{ id: 'done', label: 'Done', count: of((item) => item.status === 'done') },
			{ id: 'failed', label: 'Failed', count: of((item) => item.status === 'failed') }
		];
	}

	get shown(): DownloadItem[] {
		return this.items;
	}

	async narrow(
		changes: Partial<{
			filter: QueueFilter;
			siteNames: readonly string[];
			sort: QueueSort;
			search: string;
		}>
	): Promise<void> {
		if (changes.filter !== undefined) this.filter = changes.filter;
		if (changes.siteNames !== undefined) this.siteNames = [...changes.siteNames];
		if (changes.sort !== undefined) this.sort = changes.sort;
		if (changes.search !== undefined) this.search = changes.search;
		this.offset = 0;
		await this.refresh();
	}

	async turnTo(pointer: string): Promise<DownloadItem | undefined> {
		const isIt = (one: DownloadItem) => one.id === pointer || one.job_id === pointer;
		const narrowed = this.filter !== 'all' || this.search !== '' || this.siteNames.length > 0;
		if (!narrowed && this.items.some(isIt)) return this.items.find(isIt);
		let before: number | null = null;
		if (this.sort === 'newest') {
			try {
				const place = await api.get('/downloads/place', {
					query: { row: pointer }
				});
				before = place.before ?? null;
			} catch {}
		}
		this.filter = 'all';
		this.search = '';
		this.siteNames = [];
		this.offset = before === null ? 0 : Math.floor(before / PAGE) * PAGE;
		await this.refresh();
		return this.items.find(isIt);
	}

	async turn(offset: number): Promise<void> {
		this.offset = Math.max(0, offset);
		await this.refresh();
	}

	#asked = 0;

	async refresh(): Promise<void> {
		if (this.refused) return;
		const asked = ++this.#asked;
		try {
			const page = await api.get('/downloads', {
				query: {
					limit: PAGE,
					offset: this.offset,
					show: this.filter,
					site: this.siteNames.length > 0 ? this.siteNames : undefined,
					q: this.search.trim() || undefined,
					sort: this.sort
				}
			});
			if (asked !== this.#asked) return;
			this.items = page.downloads;
			this.loaded = true;
			this.total = page.total;
			this.summary = page.summary;
			this.matched = page.matched ?? page.total;
			this.counts = page.counts ?? {};
			this.problem = null;
			if (this.items.length === 0 && this.offset > 0 && this.matched > 0) {
				this.offset = Math.max(0, Math.floor((this.matched - 1) / PAGE) * PAGE);
				await this.refresh();
			}
		} catch (error) {
			if (asked !== this.#asked) return;
			if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
				this.problem = NOT_ALLOWED;
				this.refused = true;
			} else if (error instanceof ApiError) {
				this.problem = error.message;
			} else {
				this.problem = UNREACHABLE;
			}
		}
	}

	async submit(url: string, choices: PasteChoices = {}): Promise<string | undefined> {
		this.busy = true;
		this.submitError = undefined;
		this.repeated = [];
		try {
			await api.post('/downloads', { body: { url, ...choiceBody(choices) } });
			await this.refresh();
			return undefined;
		} catch (error) {
			this.submitError = describe(error);
			return this.submitError;
		} finally {
			this.busy = false;
		}
	}

	async submitMany(urls: string[], choices: PasteChoices = {}): Promise<PastedLinks | undefined> {
		this.busy = true;
		this.submitError = undefined;
		this.repeated = [];
		try {
			const answer = await api.post('/downloads/links', {
				body: { urls, ...choiceBody(choices) }
			});
			await this.refresh();
			this.submitError = said(answer);
			this.repeated = answer.repeated ?? [];
			return answer;
		} catch (error) {
			this.submitError = describe(error);
			return undefined;
		} finally {
			this.busy = false;
		}
	}

	async preview(url: string, choices: PasteChoices = {}): Promise<BulkPreview | undefined> {
		this.busy = true;
		this.submitError = undefined;
		this.repeated = [];
		try {
			return await api.post('/downloads/bulk-preview', {
				body: { url, ...choiceBody(choices) }
			});
		} catch (error) {
			this.submitError = describe(error);
			return undefined;
		} finally {
			this.busy = false;
		}
	}

	async queueAll(url: string, choices: PasteChoices = {}): Promise<string | undefined> {
		this.busy = true;
		this.submitError = undefined;
		this.repeated = [];
		try {
			await api.post('/downloads/bulk', { body: { url, ...choiceBody(choices) } });
			await this.refresh();
			return undefined;
		} catch (error) {
			this.submitError = describe(error);
			return this.submitError;
		} finally {
			this.busy = false;
		}
	}

	async cancel(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/cancel`);
	}

	async anyway(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/anyway`);
	}

	async retry(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/retry`);
	}

	async first(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/first`);
	}

	async pause(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/pause`);
	}

	async resume(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/resume`);
	}

	async remove(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/remove`);
	}

	async restore(id: string): Promise<void> {
		await this.#act(`/downloads/${id}/restore`);
	}

	async removeRows(ids: string[]): Promise<void> {
		for (const id of ids) await this.remove(id);
		const said =
			ids.length === 1
				? 'Removed from the list'
				: `${counted(ids.length)} downloads removed from the list`;
		toasts.show(said, {
			action: {
				label: 'Undo',
				run: () => {
					void (async () => {
						for (const id of ids) await this.restore(id);
					})();
				}
			}
		});
	}

	async #act(path: DownloadVerb): Promise<void> {
		try {
			await api.post(path);
			await this.refresh();
		} catch {}
	}
}
