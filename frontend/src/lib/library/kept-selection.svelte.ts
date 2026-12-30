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

	#following = 0;
	#letGo = false;

	private constructor(answer: KeptAnswer) {
		this.id = answer.id;
		this.#take(answer);
	}

	/** Have the server keep every file this wall's question matches. */
	static async make(
		query: Record<string, string | readonly string[]>,
		wall: string
	): Promise<KeptSelection> {
		return new KeptSelection(
			await api.post<KeptAnswer>('/selections', {
				query: { ...query, wall: wall.slice(0, WALL_LENGTH) }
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

	/** Whether the server still has it: a newer one of the same wall takes its place. */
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
		if (!this.#letGo || this.#following > 0) return;
		// One already gone, or not reached, goes with the day's own clearing.
		void api.del(addressOf(this.id)).catch(() => undefined);
	}

	/** Follow the task an action was handed to, from the app rather than a screen: one toast until
	 * it ends, then every wall reads again. `wording` is a finished task's note as this person is
	 * told it. */
	async follow(
		jobId: string,
		files: number,
		wording: (note: string) => string = (note) => note
	): Promise<void> {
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
		if (turn !== accountTurn()) {
			toasts.dismiss(toast);
			return;
		}
		this.#deleteWhenDone();
		recorded.changed();
		libraryChanges.changed();
		const { words, tone } = outcome(ended && { ...ended, note: wording(ended.note ?? '') });
		const door = ended?.undo;
		const undo = door ? { label: 'Undo', run: () => void takeBack(door, words) } : undefined;
		if (toasts.has(toast)) toasts.settle(toast, words, tone, undefined, undo);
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
				const { task } = await api.get<KeptAnswer>(addressOf(this.id));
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
}
