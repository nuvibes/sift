import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { isFinished } from '$lib/jobs/queue.svelte';
import { ESTIMATING } from '$lib/jobs/estimating';
import { sayLeft } from '$lib/jobs/family';
import { sayWindow } from '$lib/shell/when';
import type { components } from '$lib/api/schema';

/* LIVE: followed by lib/settings-ui/Maintenance.svelte (load on the jobs bell) */

export type Leftovers = components['schemas']['LeftoversView'];

type LeftoverFiles = components['schemas']['LeftoverFiles'];
type HistoryLink = components['schemas']['HistoryLink'];

interface Listing {
	name: string;
	first: HistoryLink[];
	read: number;
	unlisted: number;
	next: string | null;
	needsUnlock: boolean;
	failed: boolean;
	failure?: unknown;
}

type JobsPage = components['schemas']['JobsPage'];
type JobRow = components['schemas']['JobView'];

interface TidyRun {
	jobId: string;
	state: string;
	fraction: number;
	note: string | null;
	timeLeft: string | null;
}

const PACE_AFTER_MS = 20_000;
const PACE_FROM = 0.02;
const RATIO = 1.3;

function refusal(error: unknown): string {
	return error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
}

export class Tidy {
	leftovers = $state<Leftovers[]>([]);
	loaded = $state(false);
	loading = $state(false);
	problem = $state<string | null>(null);
	failure = $state<unknown>(null);
	busy = $state(false);

	lastRun = $state<{ title: string; removed: number; noun: string; nouns: string } | null>(null);

	surveying = $state(false);

	get lastSurveyed(): number | null {
		const times = this.leftovers
			.map((one) => one.surveyed_at)
			.filter((at): at is number => at !== null && at !== undefined);
		return times.length ? Math.min(...times) : null;
	}

	get unsurveyed(): boolean {
		return this.leftovers.some((one) => one.count === null);
	}

	async survey(): Promise<void> {
		this.problem = null;
		try {
			await api.post<components['schemas']['SurveyStarted']>('/tidy/survey', { body: {} });
			this.surveying = true;
		} catch (error) {
			this.problem = refusal(error);
		}
	}

	listing = $state<Listing | null>(null);

	async list(one: Leftovers): Promise<void> {
		this.listing = null;
		if (!one.listed || !one.count) return;
		const { name } = one;
		this.listing = {
			name,
			first: [],
			unlisted: 0,
			next: '',
			read: 0,
			needsUnlock: false,
			failed: false
		};
		const first = await this.#page();
		if (this.listing?.name === name) this.listing.first = first;
	}

	readonly moreFiles = (): Promise<HistoryLink[]> => this.#page();

	async #page(): Promise<HistoryLink[]> {
		const at = this.listing;
		if (!at || at.next === null) return [];
		try {
			const page = await api.get<LeftoverFiles>(`/tidy/${at.name}/files`, {
				query: at.next ? { after: at.next } : {}
			});
			at.next = page.next ?? null;
			at.unlisted += page.unlisted ?? 0;
			at.needsUnlock = page.needs_unlock ?? false;
			at.read += page.files.length;
			return page.files;
		} catch (error) {
			[at.failed, at.failure] = [true, error];
			return [];
		}
	}

	optimized = $state<{ freed: number; now: number } | null>(null);

	async optimize(): Promise<string | undefined> {
		this.busy = true;
		try {
			const answer = await api.post<components['schemas']['OptimizeResult']>(
				'/tidy/database/optimize',
				{ body: {} }
			);
			this.optimized = { freed: answer.freed_bytes, now: answer.now_bytes };
			return undefined;
		} catch (error) {
			return refusal(error);
		} finally {
			this.busy = false;
		}
	}

	rebuildable = $state<number | null>(null);
	rebuilding = $state<number | null>(null);
	rebuildCounted = $state(false);

	async countRebuildable(): Promise<void> {
		try {
			this.rebuildable = (
				await api.get<components['schemas']['Rebuilding']>('/jobs/rebuild-thumbnails')
			).total;
		} catch {
			this.rebuildable = null;
		} finally {
			this.rebuildCounted = true;
		}
	}

	async rebuildThumbnails(): Promise<string | undefined> {
		this.busy = true;
		try {
			this.rebuilding = (
				await api.post<components['schemas']['Rebuilding']>('/jobs/rebuild-thumbnails', {
					body: {}
				})
			).queued;
			return undefined;
		} catch (error) {
			return refusal(error);
		} finally {
			this.busy = false;
		}
	}

	restyleable = $state<number | null>(null);
	restyling = $state(false);
	restyleCounted = $state(false);

	async countRestyleable(): Promise<void> {
		try {
			this.restyleable = (
				await api.get<components['schemas']['Rebuilding']>('/jobs/rebuild-previews')
			).total;
		} catch {
			this.restyleable = null;
		} finally {
			this.restyleCounted = true;
		}
	}

	async rebuildPreviews(): Promise<string | undefined> {
		this.busy = true;
		try {
			await api.post<components['schemas']['Rebuilding']>('/jobs/rebuild-previews', { body: {} });
			this.restyling = true;
			return undefined;
		} catch (error) {
			return refusal(error);
		} finally {
			this.busy = false;
		}
	}

	async load(): Promise<void> {
		this.loading = true;
		this.problem = null;
		try {
			const answer = await api.get<components['schemas']['TidyView']>('/tidy');
			this.leftovers = answer.leftovers;
			this.surveying = answer.surveying;
			this.loaded = true;
			void this.follow();
			void this.countRebuildable();
			void this.countRestyleable();
		} catch (error) {
			this.failure = error;
			if (this.loaded) this.problem = refusal(error);
		} finally {
			this.loading = false;
		}
	}

	runs = $state<Record<string, TidyRun>>({});

	#firstSeen = new Map<string, { at: number; fraction: number }>();

	get following(): boolean {
		return Object.values(this.runs).some((one) => !isFinished(one.state));
	}

	async follow(now: () => number = Date.now): Promise<void> {
		const found: Record<string, TidyRun> = {};
		for (const one of this.leftovers) {
			if (!one.job) continue;
			try {
				const page = await api.get<JobsPage>('/jobs', { query: { type: one.job, limit: 50 } });
				const run = this.#runOf(page.jobs, now());
				if (run) found[one.name] = run;
			} catch {
				const kept = this.runs[one.name];
				if (kept) found[one.name] = kept;
			}
		}
		this.runs = found;
	}

	#runOf(jobs: readonly JobRow[], at: number): TidyRun | null {
		const live = jobs.find((job) => !isFinished(job.state));
		const job =
			live ?? [...jobs].sort((one, two) => two.updated_at - one.updated_at).find((one) => one.note);
		if (!job) return null;
		return {
			jobId: job.id,
			state: job.state,
			fraction: job.progress,
			note: job.note ?? null,
			timeLeft: live ? this.#timeLeft(job.id, job.state, job.progress, at) : null
		};
	}

	#timeLeft(jobId: string, state: string, fraction: number, at: number): string {
		if (state !== 'running') return ESTIMATING;
		const first = this.#firstSeen.get(jobId);
		if (!first) {
			this.#firstSeen.set(jobId, { at, fraction });
			return ESTIMATING;
		}
		const moved = fraction - first.fraction;
		const took = at - first.at;
		if (took < PACE_AFTER_MS || moved < PACE_FROM) return ESTIMATING;
		const seconds = (((1 - fraction) / moved) * took) / 1000;
		return sayLeft(sayWindow(seconds / RATIO, seconds * RATIO));
	}

	get worthDoing(): Leftovers[] {
		return [
			...this.leftovers.filter((one) => (one.count ?? 0) > 0),
			...this.leftovers.filter((one) => !((one.count ?? 0) > 0))
		];
	}

	get anythingToDo(): boolean {
		return this.leftovers.some((one) => (one.count ?? 0) > 0);
	}

	async run(one: Leftovers): Promise<void> {
		this.busy = true;
		this.problem = null;
		try {
			const answer = await api.post<components['schemas']['TidyResult']>(`/tidy/${one.name}`);
			this.leftovers = answer.leftovers;
			this.surveying = answer.surveying;
			this.lastRun = answer.queued
				? null
				: { title: one.title, removed: answer.removed, noun: one.noun, nouns: one.nouns };
			if (answer.queued) void this.follow();
		} catch (error) {
			this.problem = refusal(error);
		} finally {
			this.busy = false;
		}
	}
}
