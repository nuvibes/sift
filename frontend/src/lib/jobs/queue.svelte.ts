import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { imports } from '$lib/library/imports.svelte';
import { SvelteSet } from 'svelte/reactivity';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { JobsPage, StepsPage } from './family';
import { OneRead } from './one-read';

/* LIVE: followed by lib/jobs/JobsScreen.svelte (refresh on the jobs bell) */

export type JobState = components['schemas']['JobState'];

const FINISHED_STATES: readonly JobState[] = ['done', 'failed', 'canceled'];

export function isFinished(state: string): boolean {
	return (FINISHED_STATES as readonly string[]).includes(state);
}

const NOT_ALLOWED = 'Sign in as an admin to see Activity.';

const STEPS_PAGE = 50;

const MOST_PER_READ = 200;

export const QUEUE_PAGE = 20;

const UNFINISHED: readonly JobState[] = ['running', 'blocked', 'paused', 'queued'];

const LISTED_TO_CANCEL = 50;

export type Which = components['schemas']['WhichWork'];

export const OLDER_KINDS = ':older';

export interface Took {
	count: number;
	task?: components['schemas']['NamedTask'] | null;
}

export class Queue {
	filter = $state<JobState | null>(null);
	kind = $state<string | null>(null);
	offset = $state(0);

	#page = $state<JobsPage | null>(null);
	#answers = $state<string | null>(null);
	#problem = $state<string | null>(null);
	#live = $state(false);
	#refused = false;

	#reads = new OneRead(() => this.#readOnce());

	#open = new SvelteSet<string>();
	#steps = $state<Record<string, StepsPage>>({});

	get page(): JobsPage | null {
		return this.#page;
	}

	get listed(): JobsPage | null {
		return this.#answers === this.#asking() ? this.#page : null;
	}

	#asking(): string {
		return `${this.filter ?? ''}|${this.kind ?? ''}`;
	}

	get live(): boolean {
		return this.#live;
	}

	get problem(): string | null {
		return this.#problem;
	}

	get folded(): boolean {
		return this.kind === null;
	}

	setFilter(state: JobState | null): Promise<void> {
		if (this.filter === state) return Promise.resolve();
		this.filter = state;
		this.offset = 0;
		return this.refresh();
	}

	setKind(kind: string | null): Promise<void> {
		if (this.kind === kind) return Promise.resolve();
		this.kind = kind;
		this.offset = 0;
		return this.refresh();
	}

	goTo(offset: number): Promise<void> {
		this.offset = Math.max(0, offset);
		return this.refresh();
	}

	isOpen(id: string): boolean {
		return this.#open.has(id);
	}

	stepsOf(id: string): StepsPage | null {
		return this.#steps[id] ?? null;
	}

	async toggle(id: string): Promise<void> {
		if (this.#open.has(id)) {
			this.#open.delete(id);
			delete this.#steps[id];
			return;
		}
		this.#open.add(id);
		await this.#readSteps(id, STEPS_PAGE);
	}

	async moreSteps(id: string): Promise<void> {
		const shown = this.#steps[id]?.jobs.length ?? 0;
		await this.#readSteps(id, shown + STEPS_PAGE);
	}

	async #readSteps(id: string, wanted: number): Promise<void> {
		const jobs: StepsPage['jobs'] = [];
		let total = 0;
		let atLeast = false;
		try {
			while (jobs.length < wanted) {
				const limit = Math.min(MOST_PER_READ, wanted - jobs.length);
				const page = await api.get<StepsPage>(`/jobs/${id}/steps`, {
					query: { limit, offset: jobs.length }
				});
				jobs.push(...page.jobs);
				total = page.total;
				atLeast = page.at_least;
				if (page.jobs.length < limit) break;
			}
		} catch (error) {
			if (error instanceof ApiError && error.status === 404) {
				this.#open.delete(id);
				delete this.#steps[id];
			}
			return;
		}
		if (!this.#open.has(id)) return;
		this.#steps[id] = { jobs, total, at_least: atLeast };
	}

	async retry(id: string): Promise<void> {
		await api.post(`/jobs/${id}/retry`);
		await this.refresh();
	}

	async retryFailed(): Promise<Took> {
		const { retried, task } =
			await api.post<components['schemas']['Retried']>('/jobs/retry-failed');
		await this.refresh();
		return { count: retried, task };
	}

	async clearFailed(): Promise<Took> {
		const { cleared, task } =
			await api.post<components['schemas']['Cleared']>('/jobs/clear-failed');
		await this.refresh();
		return { count: cleared, task };
	}

	async retryCanceled(): Promise<Took> {
		const { retried, task } =
			await api.post<components['schemas']['Retried']>('/jobs/retry-canceled');
		await this.refresh();
		return { count: retried, task };
	}

	async clearCanceled(): Promise<Took> {
		const { cleared, task } =
			await api.post<components['schemas']['Cleared']>('/jobs/clear-canceled');
		await this.refresh();
		return { count: cleared, task };
	}

	async cancel(id: string): Promise<void> {
		this.#canceling.add(id);
		this.#page = this.#withCancels(this.#page);
		try {
			await api.post(`/jobs/${id}/cancel`);
		} catch (error) {
			this.#canceling.delete(id);
			await this.refresh();
			throw error;
		}
		try {
			await this.refresh();
		} finally {
			this.#canceling.delete(id);
		}
	}

	#canceling = new Set<string>();

	#withCancels(page: JobsPage | null): JobsPage | null {
		if (page === null || this.#canceling.size === 0) return page;
		return {
			...page,
			jobs: page.jobs.map((job) =>
				this.#canceling.has(job.id) && !FINISHED_STATES.includes(job.state)
					? { ...job, state: 'canceled' as const }
					: job
			)
		};
	}

	async cancelAll(): Promise<Took> {
		const { runs, task } = await api.post<components['schemas']['Stopped']>('/jobs/cancel-all');
		await this.refresh();
		return { count: runs ?? 0, task };
	}

	async pause(which: readonly Which[], paused: boolean): Promise<void> {
		try {
			for (const one of which)
				await api.post(paused ? '/jobs/pause' : '/jobs/resume', { body: one });
		} finally {
			await this.refresh();
		}
	}

	async resumeAll(): Promise<void> {
		await api.post('/jobs/resume-all');
		await this.refresh();
	}

	async cancelWork(which: readonly Which[]): Promise<Took> {
		const took: Took = { count: 0, task: null };
		try {
			for (const one of which) {
				const { stopped, task } = await api.post<components['schemas']['Stopped']>(
					'/jobs/cancel-work',
					{ body: one }
				);
				took.count += stopped;
				took.task = task ?? took.task;
			}
		} finally {
			await this.refresh();
		}
		return took;
	}

	async unfinished(): Promise<JobsPage['jobs']> {
		const pages = await Promise.all(
			UNFINISHED.map((state) =>
				api.get<JobsPage>('/jobs', { query: { fold: true, state, limit: LISTED_TO_CANCEL } })
			)
		);
		return pages.flatMap((page) => page.jobs).filter((job) => job.later?.why !== 'schedule');
	}

	get runs(): JobsPage['runs'] {
		return this.#page?.runs ?? null;
	}

	get paused(): boolean {
		return this.#page?.paused ?? false;
	}

	refresh(): Promise<void> {
		return this.#reads.ask();
	}

	async #readOnce(): Promise<void> {
		if (this.#refused) return;
		const asked = this.#asking();
		const state = this.filter;
		const kind = this.kind;
		const at = this.offset;
		try {
			const paging = { limit: QUEUE_PAGE, offset: at };
			const narrowed = {
				...(state === null ? {} : { state }),
				...(kind === null ? {} : kind === OLDER_KINDS ? { older: true } : { type: kind })
			};
			const sent = imports.sent();
			const page = await api.get<JobsPage>('/jobs', {
				query: this.folded
					? { fold: true, ...(state === null ? {} : { state }), ...paging }
					: { ...narrowed, ...paging }
			});
			imports.hold(page, sent);
			if (this.#asking() !== asked || this.offset !== at) return;
			if (at > 0 && at >= page.total) {
				this.offset = Math.max(0, Math.floor((page.total - 1) / QUEUE_PAGE) * QUEUE_PAGE);
				this.#reads.again();
				return;
			}
			this.#page = this.#withCancels(page);
			this.#answers = asked;
			this.#problem = null;
			this.#live = true;
		} catch (error) {
			this.#live = false;
			if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
				this.#problem = NOT_ALLOWED;
				this.#refused = true;
				return;
			}
			this.#problem = error instanceof ApiError ? error.message : UNREACHABLE;
			return;
		}
		await Promise.all(
			[...this.#open].map((id) =>
				this.#readSteps(id, Math.max(STEPS_PAGE, this.#steps[id]?.jobs.length ?? 0))
			)
		);
	}
}
