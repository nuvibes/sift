/* The two long-running things this feature does, followed from outside any one screen. */

import { filesSaid } from '$lib/entity/entity-counts';
import { ModelFetchWatch } from '$lib/jobs/model-fetch';
import { passTime } from '$lib/jobs/family';
import { CALCULATING_FIRST_FILES } from '$lib/jobs/calculating';
import { Queue } from '$lib/jobs/queue.svelte';
import { settingChanges } from '$lib/library/changes.svelte';
import {
	FETCHING_MODELS,
	semanticAvailable,
	semanticCoverage,
	semanticStatus,
	type SemanticStatus
} from '$lib/search/semantic.svelte';
import type { SmartSearchGreyed } from '$lib/search/why-greyed';

/** How often a run is asked how far it has got. The same pace the recognition pane uses: fast
 *  enough to look live, slow enough not to be a second load on a machine that is busy. */
const WATCH_EVERY = 2000;

/** How often Activity's rows are read for the time left. */
const ACTIVITY_EVERY = 5000;

/* Fetching the models: the model download watcher (`model-fetch`), with the sentence when they
 * arrive and the switch in the search box that turns on when they do. */
class ModelFetch extends ModelFetchWatch {
	constructor() {
		super(FETCHING_MODELS, async () => {
			const state = await semanticStatus().catch(() => null);
			void availability.refresh();
			return state?.ready ? 'Sift downloaded the models. You can use Smart Search now.' : null;
		});
	}
}

class Describing {
	/** The status, re-read while there is work left. Null until the first read lands. */
	status = $state<SemanticStatus | null>(null);
	outcome = $state<string | null>(null);

	#generation = 0;

	/* Whether anything is actually being done right now. */
	get running(): boolean {
		if (this.status === null || !this.status.ready) return false;
		return this.status.running_jobs > 0;
	}

	/** Work left, and nothing doing it. The state a run that was interrupted leaves behind, and
	 *  the one a screen must not draw as progress. */
	get stopped(): boolean {
		const state = this.status;
		if (state === null) return false;
		return state.ready && state.waiting_files > 0 && state.running_jobs === 0;
	}

	get done(): number {
		return this.status?.described_files ?? 0;
	}

	get left(): number {
		return this.status?.waiting_files ?? 0;
	}

	/* Activity's rows, read while describing runs, and when they were last asked for. */
	#activity = new Queue();
	#askedAt = 0;

	/** How long is left as Activity's Time left says it for meaning: a range, or Calculating. */
	get timeLeft(): string {
		return passTime(this.#activity.page, 'semantic') ?? CALCULATING_FIRST_FILES;
	}

	/** How far through, as a fraction. Null when there is nothing to divide by: a fresh install
	 *  with nothing described and nothing waiting is not "0% done", it is not started. */
	get fraction(): number | null {
		const total = this.done + this.left;
		if (total <= 0) return null;
		return this.done / total;
	}

	/** Read once, and keep reading for as long as there is work. */
	async attach(): Promise<void> {
		this.#generation += 1;
		await this.#poll(this.#generation, { immediately: true, asked: false });
	}

	/** An Identify run with Meaning was just asked for here: read afresh, and keep reading. */
	follow(): void {
		this.outcome = null;
		this.#askedAt = 0;
		this.#generation += 1;
		void this.#poll(this.#generation, { immediately: false, asked: true });
	}

	/** Stop reading. The counts stay on screen; only the polling ends. */
	detach(): void {
		this.#generation += 1;
	}

	async #poll(
		mine: number,
		{ immediately, asked }: { immediately: boolean; asked: boolean }
	): Promise<void> {
		let first = immediately;
		// Only a watch that asked for describing, or saw it under way, can see it stop.
		let under = asked;
		for (;;) {
			if (!first) await new Promise((resume) => setTimeout(resume, WATCH_EVERY));
			first = false;
			if (mine !== this.#generation) return;
			const state = await semanticStatus().catch(() => null);
			if (mine !== this.#generation) return;
			if (state === null) {
				// One read that failed is no end of a run: given up on here, the figures of a run under
				// way would stay on screen for good.
				if (under) continue;
				return;
			}
			this.status = state;
			if (state.running_jobs > 0 && Date.now() - this.#askedAt >= ACTIVITY_EVERY) {
				this.#askedAt = Date.now();
				void this.#activity.refresh();
			}
			if (!state.ready) {
				// Switched off, or the models went. Every job stops on its own (each checks the
				// switch first), so there is nothing to cancel, only a screen to stop lying.
				if (under)
					this.outcome =
						'Smart Search stopped processing files. Sift keeps the ones that are already done.';
				return;
			}
			under ||= state.running_jobs > 0;
			if (state.running_jobs > 0) continue;
			if (state.waiting_files > 0) {
				// Nothing running and work left. Stopped, not finished, and said so plainly,
				// because the alternative is a bar that never moves again and no way to tell why.
				this.outcome =
					`Smart Search stopped processing files, with ${filesSaid(state.waiting_files)} remaining. ` +
					'To continue, use Run now on Identify in Import tasks.';
				return;
			}
			if (this.outcome === null && this.done > 0) {
				this.outcome = 'Sift processed every file it can open for Smart Search.';
			}
			return;
		}
	}
}

/* Whether Smart Search can be used, and why not. */
class Availability {
	/** Null when Smart Search can be used, undefined until the first answer. */
	why = $state<SmartSearchGreyed | null | undefined>(undefined);
	#asked = false;
	#latest = 0;

	constructor() {
		// The switch may be turned in another window, or by another admin.
		settingChanges.subscribe(() => {
			if (this.#asked) void this.refresh();
		});
	}

	/** Read it, once per page load. */
	async load(): Promise<void> {
		if (this.#asked) return;
		this.#asked = true;
		await this.refresh();
	}

	/** Read it again, now. Called by whatever just changed the answer. */
	async refresh(): Promise<void> {
		const mine = (this.#latest += 1);
		let why: SmartSearchGreyed | null;
		try {
			why = (await semanticAvailable()).why;
		} catch {
			why = 'no_answer';
		}
		// An older ask landing last would put its answer over the newer one's.
		if (mine === this.#latest) this.why = why;
	}

	/** Read it again where it said no: a stopped GPU comes back and a download ends unannounced. */
	recheck(): void {
		if (this.why) void this.refresh();
	}
}

/* How much of the library a search by meaning can currently reach. */
class Coverage {
	described = $state(0);
	library = $state(0);
	#asking: Promise<void> | null = null;

	/** Read it. Concurrent asks share one request: a wall redrawing does not need two. */
	async load(): Promise<void> {
		if (this.#asking) return this.#asking;
		this.#asking = this.#read();
		try {
			await this.#asking;
		} finally {
			this.#asking = null;
		}
	}

	async #read(): Promise<void> {
		try {
			const answer = await semanticCoverage();
			this.described = answer.described;
			this.library = answer.library;
		} catch {
			// Nobody signed in yet, or the install cannot answer.
			this.described = 0;
			this.library = 0;
		}
	}
}

export const modelFetch = new ModelFetch();
export const describing = new Describing();
export const availability = new Availability();
export const coverage = new Coverage();
