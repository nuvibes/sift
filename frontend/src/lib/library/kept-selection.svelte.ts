// SPDX-License-Identifier: AGPL-3.0-or-later

import { api, ApiError, type ApiPath } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import type { FilesAsked } from '$lib/library/bulk';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';
import { takeBack } from '$lib/library/take-back';
import { joinCounts } from '$lib/entity/entity-counts';
import { accountTurn } from '$lib/shell/account-scoped';
import { session } from '$lib/shell/session.svelte';
import { toasts, type ToastTone } from '$lib/shell/toasts.svelte';

export const MOST_UNTICKED = 10_000;

const WALL_LENGTH = 200;

const THIS_PAGE = [...crypto.getRandomValues(new Uint8Array(6))]
	.map((one) => one.toString(16).padStart(2, '0'))
	.join('');

const LISTED_EVERY_MS = 500;

export const FOLLOWED_EVERY_MS = 1500;

const MOST_MISSED = 5;

type KeptAnswer = components['schemas']['SelectionView'];
type TaskOverAll = components['schemas']['SelectionTask'];

const ENDED: readonly string[] = ['done', 'failed', 'canceled'];

const SERVER_ID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

const wait = (ms: number) => new Promise((resume) => setTimeout(resume, ms));

function addressOf(id: string): ApiPath {
	return `/selections/${encodeURIComponent(id)}`;
}

const isGone = (error: unknown) => error instanceof ApiError && error.status === 404;

export class KeptSelection {
	readonly id: string;
	files = $state(0);
	state = $state<KeptAnswer['state']>('listing');
	readonly hidden: number | null;

	#following = 0;
	#letGo = false;
	#undoable = false;

	private constructor(answer: KeptAnswer) {
		this.id = answer.id;
		this.hidden = answer.hidden ?? null;
		this.#take(answer);
	}

	static async make(
		query: Record<string, string | readonly string[]>,
		wall: string
	): Promise<KeptSelection> {
		return new KeptSelection(
			await api.post<KeptAnswer>('/selections', {
				query: { ...query, wall: `${THIS_PAGE} ${wall}`.slice(0, WALL_LENGTH) }
			})
		);
	}

	#take(answer: KeptAnswer): void {
		this.files = answer.files;
		this.state = answer.state;
	}

	mayHold(id: string): boolean {
		return !(SERVER_ID.test(id) && SERVER_ID.test(this.id)) || id < this.id;
	}

	async listed(): Promise<boolean> {
		const turn = accountTurn();
		let missed = 0;
		while (this.state === 'listing') {
			await wait(LISTED_EVERY_MS);
			if (this.#letGo || turn !== accountTurn()) return false;
			try {
				this.#take(await api.get<KeptAnswer>(addressOf(this.id)));
				missed = 0;
			} catch (error) {
				missed += 1;
				if (isGone(error) || missed >= MOST_MISSED) this.state = 'failed';
			}
		}
		return this.state === 'ready';
	}

	async stillKept(): Promise<boolean> {
		try {
			await api.get<KeptAnswer>(addressOf(this.id));
			return true;
		} catch (error) {
			return !isGone(error);
		}
	}

	letGo(): void {
		if (this.#letGo) return;
		this.#letGo = true;
		this.#deleteWhenDone();
	}

	#deleteWhenDone(): void {
		if (!this.#letGo || this.#following > 0 || this.#undoable) return;
		void api.del(addressOf(this.id)).catch(() => undefined);
	}

	async act(
		send: () => Promise<{ job_id?: string | null }>,
		files: number,
		told?: Told
	): Promise<void> {
		this.#following += 1;
		try {
			const { job_id: jobId } = await send();
			if (jobId) void this.#follow(jobId, files, told);
		} finally {
			this.#following -= 1;
			this.#deleteWhenDone();
		}
	}

	async #follow(jobId: string, files: number, { wording, undo }: Told = {}): Promise<void> {
		this.#following += 1;
		const turn = accountTurn();
		const toast = toasts.show(SENT, {
			progress: { value: 0, max: files },
			action: { label: 'Dismiss', run: () => {} },
			...(session.isAdmin ? { close: { label: 'Cancel', run: () => void cancel(jobId) } } : {})
		});
		const ended = await this.#ended(jobId, turn, (task) =>
			toasts.advance(
				toast,
				{ value: Math.round(task.progress * files), max: files },
				joinCounts(task.title, howFar(task))
			)
		);
		this.#following -= 1;
		const theirs = ended?.state === 'done' ? undo : undefined;
		this.#undoable = theirs !== undefined && toasts.has(toast);
		if (turn !== accountTurn()) {
			toasts.dismiss(toast);
			return;
		}
		this.#deleteWhenDone();
		recorded.changed();
		libraryChanges.changed();
		const { words, tone } = outcome(
			ended && wording ? { ...ended, note: wording(ended.note ?? '') } : ended
		);
		const door = ended?.undo;
		const back = theirs ?? (door ? () => void takeBack(door, words) : undefined);
		const press = back && { label: 'Undo', run: back };
		if (toasts.has(toast)) toasts.settle(toast, words, tone, undefined, press);
		else if (tone === 'error') toasts.show(words, { tone });
	}

	async #ended(
		jobId: string,
		turn: number,
		told: (task: TaskOverAll) => void
	): Promise<TaskOverAll | null> {
		let missed = 0;
		for (;;) {
			await wait(FOLLOWED_EVERY_MS);
			if (turn !== accountTurn()) return null;
			try {
				const { task } = await api.get<KeptAnswer>(addressOf(this.id), {
					query: { task: jobId }
				});
				missed = 0;
				if (task?.job_id !== jobId) return null;
				if (ENDED.includes(task.state)) return task;
				told(task);
			} catch (error) {
				missed += 1;
				if (isGone(error) || missed >= MOST_MISSED) return null;
			}
		}
	}
}

export interface Told {
	wording?: (note: string) => string;
	undo?: () => void;
}

const SENT = 'Working on the files you selected';

async function cancel(jobId: string): Promise<void> {
	await api.post(`/jobs/${jobId}/cancel`).catch(() => undefined);
}

function howFar({ state, note }: TaskOverAll): string {
	if (state !== 'paused') return note ?? '';
	return note ? `Paused. ${note}` : 'Paused';
}

function outcome(task: TaskOverAll | null): { words: string; tone: ToastTone } {
	if (task === null)
		return {
			words: session.isAdmin
				? 'Sift is still working on those files. You can follow the task in Settings > Tasks and Activity.'
				: 'Sift is still working on those files.',
			tone: 'info'
		};
	if (task.state === 'failed')
		return {
			words: task.note || "The task didn't finish. See why in Activity.",
			tone: 'error'
		};
	if (task.state === 'canceled') return { words: task.note || 'Canceled', tone: 'info' };
	return { words: task.note || task.title, tone: 'success' };
}

export class Everything {
	readonly kept: KeptSelection;
	readonly asked: Extract<FilesAsked, { selection: unknown }>['selection'];
	readonly count: number;

	constructor(kept: KeptSelection, unticked: ReadonlySet<string>) {
		this.kept = kept;
		this.asked = { id: kept.id, except_ids: [...unticked] };
		this.count = kept.files - unticked.size;
	}

	get inHidden(): 'all' | 'none' | 'some' | 'unknown' {
		const { hidden, files } = this.kept;
		if (hidden === null) return 'unknown';
		if (hidden === 0) return 'none';
		return hidden >= files ? 'all' : 'some';
	}
}
