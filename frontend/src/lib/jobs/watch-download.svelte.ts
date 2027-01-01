import { accountTurn } from '$lib/shell/account-scoped';
import { api } from '$lib/api/client';
import { isFinished } from '$lib/jobs/queue.svelte';
import type { components } from '$lib/api/schema';

const WATCH_EVERY = 2000;

type JobRow = Pick<
	components['schemas']['JobView'],
	'id' | 'state' | 'progress' | 'note' | 'position'
>;

export async function jobProgress(
	type: string,
	jobId: string
): Promise<{
	state: string;
	progress: number;
	note: string | null;
	position: number | null;
} | null> {
	const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
		query: { type, limit: 50 }
	});
	const job = page.jobs.find((one) => one.id === jobId);
	return job
		? {
				state: job.state,
				progress: job.progress,
				note: job.note ?? null,
				position: job.position ?? null
			}
		: null;
}

async function jobToFollow(
	type: string
): Promise<{ id: string; state: string; progress: number } | null> {
	const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
		query: { type, limit: 50 }
	});
	const job = page.jobs.find((one) => !isFinished(one.state));
	return job ? { id: job.id, state: job.state, progress: job.progress } : null;
}

const WAITING_STATES: readonly string[] = ['queued', 'blocked'];

export function sayWaiting(position: number | null): string {
	if (position === null) return 'Waiting to start';
	if (position === 1) return 'Next to start';
	const ahead = position - 1;
	return `Waiting to start: ${ahead.toLocaleString()} ahead in the queue`;
}

export class DownloadWatch {
	jobId = $state<string | null>(null);
	fraction = $state(0);
	note = $state<string | null>(null);
	outcome = $state<string | null>(null);
	state = $state<string | null>(null);

	#generation = 0;

	constructor(
		private readonly type: string,
		private readonly finished: () => Promise<string>,
		private readonly lost = "Sift couldn't show the download's progress here. Open Activity to follow the download."
	) {}

	get running(): boolean {
		return this.jobId !== null;
	}

	position = $state<number | null>(null);

	get waiting(): boolean {
		return this.jobId !== null && WAITING_STATES.includes(this.state ?? '');
	}

	get status(): string {
		if (this.waiting) return sayWaiting(this.position);
		const percent = Math.round(this.fraction * 100);
		const what = this.note ?? (this.fraction >= 1 ? 'finishing up' : 'downloading');
		return `${percent}%: ${what}`;
	}

	follow(jobId: string, state = 'queued', progress = 0): void {
		this.jobId = jobId;
		this.state = state;
		this.fraction = progress;
		this.note = null;
		this.position = null;
		this.outcome = null;
		this.#generation += 1;
		void this.#watch(this.#generation, jobId);
	}

	async resume(): Promise<void> {
		if (this.jobId) return;
		const found = await jobToFollow(this.type).catch(() => null);
		if (found && !this.jobId) this.follow(found.id, found.state, found.progress);
	}

	couldNotStart(why: string): void {
		this.#generation += 1;
		this.jobId = null;
		this.state = null;
		this.outcome = why;
	}

	async #watch(mine: number, jobId: string): Promise<void> {
		const turn = accountTurn();
		for (;;) {
			await new Promise((resume) => setTimeout(resume, WATCH_EVERY));
			if (mine !== this.#generation) return;
			if (turn !== accountTurn()) {
				this.jobId = null;
				this.state = null;
				return;
			}
			let job = null;
			try {
				job = await jobProgress(this.type, jobId);
			} catch {
				this.jobId = null;
				this.state = null;
				this.outcome = this.lost;
				return;
			}
			if (mine !== this.#generation) return;
			if (!job || isFinished(job.state)) {
				this.jobId = null;
				this.state = null;
				this.outcome = await this.finished();
				return;
			}
			this.state = job.state;
			this.fraction = job.progress;
			this.note = job.note;
			this.position = job.position;
		}
	}
}
