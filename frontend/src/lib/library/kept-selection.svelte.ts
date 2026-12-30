// SPDX-License-Identifier: AGPL-3.0-or-later
/* Everything a wall matches, as one selection the server keeps: the page holds its id, how many
 * files are in it and which were unticked, and follows the task each action over it is. */

import { api, ApiError, type ApiPath } from '$lib/api/client';
import { undoAt, type UndoDoor } from '$lib/api/history';
import type { components } from '$lib/api/schema';
import type { FilesAsked } from '$lib/library/bulk';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';
import { joinCounts } from '$lib/entity/entity-counts';
import { accountTurn } from '$lib/shell/account-scoped';
import { session } from '$lib/shell/session.svelte';
import { toasts, type ToastTone } from '$lib/shell/toasts.svelte';

/** The most files that can be unticked: the server's `MOST_UNTICKED`. */
export const MOST_UNTICKED = 10_000;

/** The longest name of a wall the server takes. */
const WALL_LENGTH = 200;

/** This page's own mark: the server keeps one selection a wall, and another tab on the same wall is
 * another wall, or selecting there would let go what is selected here. */
const THIS_PAGE = [...crypto.getRandomValues(new Uint8Array(6))]
	.map((one) => one.toString(16).padStart(2, '0'))
	.join('');

/** How often a selection still being listed is asked whether it is ready. */
const LISTED_EVERY_MS = 500;

/** How often the task over a selection is asked how far it has got. */
export const FOLLOWED_EVERY_MS = 1500;

/** The questions in a row that may go unanswered before a task is lost track of. */
const MOST_MISSED = 5;

type KeptAnswer = components['schemas']['SelectionView'];
type TaskOverAll = components['schemas']['SelectionTask'];

const ENDED: readonly string[] = ['done', 'failed', 'canceled'];

/** Every id the server gives is one of these, in the order they were given out. */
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
	/** How many of its files were in Hidden as it was made; null where Hidden was locked. */
	readonly hidden: number | null;

	#following = 0;
	#letGo = false;
	/* An Undo on screen acts on it again: until one does, only the day's own clearing deletes it. */
	#undoable = false;

	private constructor(answer: KeptAnswer) {
		this.id = answer.id;
		this.hidden = answer.hidden ?? null;
		this.#take(answer);
	}

	/** Have the server keep every file this wall's question matches. */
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

	/** Whether a file can be in it: one imported since it was made is not. */
	mayHold(id: string): boolean {
		return !(SERVER_ID.test(id) && SERVER_ID.test(this.id)) || id < this.id;
	}

	/** Resolves once its files are listed; false where they could not be, or nobody waits now. */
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

	/** Whether the server still has it: a newer one of this wall in this tab takes its place once no
	 * task is at it, and it keeps only the newest few. */
	async stillKept(): Promise<boolean> {
		try {
			await api.get<KeptAnswer>(addressOf(this.id));
			return true;
		} catch (error) {
			return !isGone(error);
		}
	}

	/** Nobody has it selected any more. A task at it is still followed through it, so it is deleted
	 * once that ends. */
	letGo(): void {
		if (this.#letGo) return;
		this.#letGo = true;
		this.#deleteWhenDone();
	}

	#deleteWhenDone(): void {
		if (!this.#letGo || this.#following > 0 || this.#undoable) return;
		// One already gone, or not reached, goes with the day's own clearing.
		void api.del(addressOf(this.id)).catch(() => undefined);
	}

	/** Send an action, and follow the task it is handed to. The server deletes the files of a selection
	 * let go that no task has, so it is not told while the action is on its way. */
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

	/* Follow the task an action was handed to, from the app rather than a screen: one toast until
	 * it ends, then every wall reads again. */
	async #follow(jobId: string, files: number, { wording, undo }: Told = {}): Promise<void> {
		this.#following += 1;
		const turn = accountTurn();
		const toast = toasts.show(SENT, {
			progress: { value: 0, max: files },
			action: { label: 'Dismiss', run: () => {} },
			// Stopping a task is an admin's.
			...(session.isAdmin ? { close: { label: 'Cancel', run: () => void cancel(jobId) } } : {})
		});
		const ended = await this.#ended(jobId, turn, (task) =>
			toasts.advance(
				toast,
				{ value: Math.round(task.progress * files), max: files },
				joinCounts(task.title, task.note ?? '')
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

	/** The task once it has ended, or null where it can no longer be asked about. */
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
				/* By its own id: another action may have the selection the moment this one ends. */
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

/** How the one who pressed is told of their task. */
export interface Told {
	/** What its note says once it has ended, where the row every admin reads says less. */
	wording?: (note: string) => string;
	/** What takes it back, for an act that History does not. */
	undo?: () => void;
}

const SENT = 'Working on the files you selected';

async function cancel(jobId: string): Promise<void> {
	// A task that ended meanwhile has nothing to stop, which is what was asked.
	await api.post(`/jobs/${jobId}/cancel`).catch(() => undefined);
}

/** The Undo on a finished task's toast: the one its line has in History. */
async function takeBack(door: UndoDoor, said: string): Promise<void> {
	try {
		toasts.show(await undoAt(door, { what: said }));
	} catch (failure) {
		toasts.show("Sift couldn't undo that change", { tone: 'error', failure });
	}
	recorded.changed();
	libraryChanges.changed();
}

function outcome(task: TaskOverAll | null): { words: string; tone: ToastTone } {
	if (task === null)
		return {
			words: session.isAdmin
				? 'Sift is still working on those files. You can follow the task under Settings > Tasks and Activity.'
				: 'Sift is still working on those files.',
			tone: 'info'
		};
	if (task.state === 'failed')
		return {
			words: task.note || "The task didn't finish. Open Activity to see why.",
			tone: 'error'
		};
	if (task.state === 'canceled') return { words: task.note || 'Canceled', tone: 'info' };
	return { words: task.note || task.title, tone: 'success' };
}

/** A kept selection as a verb is handed it: which one, what was unticked, and how many are left. */
export class Everything {
	readonly kept: KeptSelection;
	readonly asked: Extract<FilesAsked, { selection: unknown }>['selection'];
	/** How many files an action over it is for. */
	readonly count: number;

	constructor(kept: KeptSelection, unticked: ReadonlySet<string>) {
		this.kept = kept;
		this.asked = { id: kept.id, except_ids: [...unticked] };
		this.count = kept.files - unticked.size;
	}

	/** How many of them Hidden holds: every one, none, or some; unknown while it is locked. */
	get inHidden(): 'all' | 'none' | 'some' | 'unknown' {
		const { hidden, files } = this.kept;
		if (hidden === null) return 'unknown';
		if (hidden === 0) return 'none';
		return hidden >= files ? 'all' : 'some';
	}
}
