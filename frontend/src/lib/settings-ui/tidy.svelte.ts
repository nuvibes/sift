/* What has built up in a library, as the Maintenance screen asks the server about it. */

import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { isFinished } from '$lib/jobs/queue.svelte';
import { CALCULATING } from '$lib/jobs/calculating';
import { sayLeft } from '$lib/jobs/family';
import { sayWindow } from '$lib/shell/when';
import type { components } from '$lib/api/schema';

/* LIVE: followed by lib/settings-ui/Maintenance.svelte (load on the jobs bell) */

export type Leftovers = components['schemas']['LeftoversView'];

type LeftoverFiles = components['schemas']['LeftoverFiles'];
type HistoryLink = components['schemas']['HistoryLink'];

/** A Cleanup row's files as far as they are read; `next` null once every page is. */
interface Listing {
	name: string;
	first: HistoryLink[];
	read: number;
	unlisted: number;
	next: string | null;
	/** Whether the server names none of them until Hidden is unlocked. */
	needsUnlock: boolean;
	failed: boolean;
	failure?: unknown;
}

type JobsPage = components['schemas']['JobsPage'];
type JobRow = components['schemas']['JobView'];

/** A Cleanup press carried out as a task, as the screen draws it. */
interface TidyRun {
	jobId: string;
	state: string;
	fraction: number;
	/** Under way, the count it has looked at; ended, what it deleted and kept, and why. */
	note: string | null;
	/** Under way, how long is left in Activity's words, or Calculating; ended, null. */
	timeLeft: string | null;
}

/** A pace is measured over at least this long ... */
const PACE_AFTER_MS = 20_000;
/** ... and this much of the work, before it is quoted. */
const PACE_FROM = 0.02;
/** Either side of the estimate, as Activity's ranges (`kernel/jobs/time_left.py` `RATIO`). */
const RATIO = 1.3;

function refusal(error: unknown): string {
	return error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
}

export class Tidy {
	leftovers = $state<Leftovers[]>([]);
	/** True once a load has succeeded. An attempt that failed leaves this false, so the screen
	   says it could not look rather than that there is nothing to do. */
	loaded = $state(false);
	loading = $state(false);
	problem = $state<string | null>(null);
	/** What was caught where the first read failed: that is the list's own line, so one failure is
	 * one line, and `problem` stays for a press and a later read. */
	failure = $state<unknown>(null);
	busy = $state(false);

	/** What the last run removed, kept so the screen can say so afterwards. */
	lastRun = $state<{ title: string; removed: number; noun: string; nouns: string } | null>(null);

	/** Whether a survey of the counts that read the disk is waiting or under way. */
	surveying = $state(false);

	/** When the counts that read the disk were last taken (the oldest of them, since one survey
	   takes them all), or null while none has been. */
	get lastSurveyed(): number | null {
		const times = this.leftovers
			.map((one) => one.surveyed_at)
			.filter((at): at is number => at !== null && at !== undefined);
		return times.length ? Math.min(...times) : null;
	}

	/** Whether any count is still waiting for its first survey. */
	get unsurveyed(): boolean {
		return this.leftovers.some((one) => one.count === null);
	}

	/** Ask for the counts that read the disk to be taken. */
	async survey(): Promise<void> {
		this.problem = null;
		try {
			await api.post<components['schemas']['SurveyStarted']>('/tidy/survey', { body: {} });
			this.surveying = true;
		} catch (error) {
			this.problem = refusal(error);
		}
	}

	/* --- the files a Cleanup row counts, read before they go ---------------------------------- */

	/** The files of the row being asked about, as far as they are read, or null while none is. */
	listing = $state<Listing | null>(null);

	/** Read the first page of what this row would delete, for a row whose files can be named. */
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

	/** The next page, as `HistorySentence` asks for it. */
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

	/* --- settling the database down ----------------------------------------------------------- */

	/** What the last optimize freed, so the screen can report a change nobody can otherwise see. */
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

	/* --- making every picture again
	 * ------------------------------------------------------------ */

	/** How many files a rebuild would touch, or null while that has not been asked. */
	rebuildable = $state<number | null>(null);
	/** How many jobs the last rebuild queued, so the screen can say it happened. */
	rebuilding = $state<number | null>(null);
	/** Whether that count has been answered, read or not: unknown is not yet "couldn't". */
	rebuildCounted = $state(false);

	async countRebuildable(): Promise<void> {
		try {
			this.rebuildable = (
				await api.get<components['schemas']['Rebuilding']>('/jobs/rebuild-thumbnails')
			).total;
		} catch {
			// A count that could not be read is left unknown.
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

	/* --- bringing the hover clips up to the shape that is set
	 * ---------------------------------- */

	/** How many files have a hover clip of another shape, or null while that has not been asked. */
	restyleable = $state<number | null>(null);
	/** Whether the last press was accepted, so the screen can say it happened. */
	restyling = $state(false);
	/** Whether that count has been answered, as above. */
	restyleCounted = $state(false);

	async countRestyleable(): Promise<void> {
		try {
			this.restyleable = (
				await api.get<components['schemas']['Rebuilding']>('/jobs/rebuild-previews')
			).total;
		} catch {
			// Left unknown, like the count above: a row that says so and offers no button beats one
			// offering a button over a number nobody has.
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
			// A Cleanup task under way, or the last one's outcome, beside its row.
			void this.follow();
			// Alongside, not before: the tidy list is what this screen is mostly about, and a slow
			// count of the library must not hold it back.
			void this.countRebuildable();
			void this.countRestyleable();
		} catch (error) {
			this.failure = error;
			if (this.loaded) this.problem = refusal(error);
		} finally {
			this.loading = false;
		}
	}

	/* --- a Cleanup press carried out as a task ------------------------------------------------ */

	/** Each task-backed tidying's run, by the tidying's name: the one under way, or else the last
	   one that ended, whose note says what it deleted and what it kept and why. */
	runs = $state<Record<string, TidyRun>>({});

	/* Where each run was first seen under way, for a pace measured here and nowhere else. */
	#firstSeen = new Map<string, { at: number; fraction: number }>();

	/** Whether any task-backed tidying is waiting or under way, so the screen keeps asking. */
	get following(): boolean {
		return Object.values(this.runs).some((one) => !isFinished(one.state));
	}

	/** Ask how each task-backed tidying's run stands. Safe on every bell: it only reads. */
	async follow(now: () => number = Date.now): Promise<void> {
		const found: Record<string, TidyRun> = {};
		for (const one of this.leftovers) {
			if (!one.job) continue;
			try {
				const page = await api.get<JobsPage>('/jobs', { query: { type: one.job, limit: 50 } });
				const run = this.#runOf(page.jobs, now());
				if (run) found[one.name] = run;
			} catch {
				// Unknown for now: the row keeps what it last drew.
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

	/** Time left from the pace this screen has watched, said only once it is a pace: at least
	   `PACE_AFTER_MS` of it, over at least `PACE_FROM` of the work. Until then, Calculating. */
	#timeLeft(jobId: string, state: string, fraction: number, at: number): string {
		if (state !== 'running') return CALCULATING;
		const first = this.#firstSeen.get(jobId);
		if (!first) {
			this.#firstSeen.set(jobId, { at, fraction });
			return CALCULATING;
		}
		const moved = fraction - first.fraction;
		const took = at - first.at;
		if (took < PACE_AFTER_MS || moved < PACE_FROM) return CALCULATING;
		const seconds = (((1 - fraction) / moved) * took) / 1000;
		return sayLeft(sayWindow(seconds / RATIO, seconds * RATIO));
	}

	/* Everything, with what there is to do first. */
	get worthDoing(): Leftovers[] {
		return [
			...this.leftovers.filter((one) => (one.count ?? 0) > 0),
			...this.leftovers.filter((one) => !((one.count ?? 0) > 0))
		];
	}

	/** Whether anything at all has built up. What the screen says when nothing has. */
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
			// Handed to a task, nothing has gone yet: the row says it is under way instead.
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
