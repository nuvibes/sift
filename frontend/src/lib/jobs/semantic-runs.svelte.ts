import { filesSaid } from '$lib/entity/entity-counts';
import { ModelFetchWatch } from '$lib/jobs/model-fetch';
import { passTime } from '$lib/jobs/family';
import { ESTIMATING_FIRST_FILES } from '$lib/jobs/estimating';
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

const WATCH_EVERY = 2000;

const ACTIVITY_EVERY = 5000;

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
	status = $state<SemanticStatus | null>(null);
	outcome = $state<string | null>(null);

	#generation = 0;

	get running(): boolean {
		if (this.status === null || !this.status.ready) return false;
		return this.status.running_jobs > 0;
	}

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

	#activity = new Queue();
	#askedAt = 0;

	get timeLeft(): string {
		return passTime(this.#activity.page, 'semantic') ?? ESTIMATING_FIRST_FILES;
	}

	get fraction(): number | null {
		const total = this.done + this.left;
		if (total <= 0) return null;
		return this.done / total;
	}

	async attach(): Promise<void> {
		this.#generation += 1;
		await this.#poll(this.#generation, { immediately: true, asked: false });
	}

	follow(): void {
		this.outcome = null;
		this.#askedAt = 0;
		this.#generation += 1;
		void this.#poll(this.#generation, { immediately: false, asked: true });
	}

	detach(): void {
		this.#generation += 1;
	}

	async #poll(
		mine: number,
		{ immediately, asked }: { immediately: boolean; asked: boolean }
	): Promise<void> {
		let first = immediately;
		let under = asked;
		for (;;) {
			if (!first) await new Promise((resume) => setTimeout(resume, WATCH_EVERY));
			first = false;
			if (mine !== this.#generation) return;
			const state = await semanticStatus().catch(() => null);
			if (mine !== this.#generation) return;
			if (state === null) {
				if (under) continue;
				return;
			}
			this.status = state;
			if (state.running_jobs > 0 && Date.now() - this.#askedAt >= ACTIVITY_EVERY) {
				this.#askedAt = Date.now();
				void this.#activity.refresh();
			}
			if (!state.ready) {
				if (under)
					this.outcome =
						'Smart Search stopped processing files. Sift keeps the ones that are already done.';
				return;
			}
			under ||= state.running_jobs > 0;
			if (state.running_jobs > 0) continue;
			if (state.waiting_files > 0) {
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

class Availability {
	why = $state<SmartSearchGreyed | null | undefined>(undefined);
	#asked = false;
	#latest = 0;

	constructor() {
		settingChanges.subscribe(() => {
			if (this.#asked) void this.refresh();
		});
	}

	async load(): Promise<void> {
		if (this.#asked) return;
		this.#asked = true;
		await this.refresh();
	}

	async refresh(): Promise<void> {
		const mine = (this.#latest += 1);
		let why: SmartSearchGreyed | null;
		try {
			why = (await semanticAvailable()).why;
		} catch {
			why = 'no_answer';
		}
		if (mine === this.#latest) this.why = why;
	}

	recheck(): void {
		if (this.why) void this.refresh();
	}
}

class Coverage {
	described = $state(0);
	library = $state(0);
	#asking: Promise<void> | null = null;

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
			this.described = 0;
			this.library = 0;
		}
	}
}

export const modelFetch = new ModelFetch();
export const describing = new Describing();
export const availability = new Availability();
export const coverage = new Coverage();
