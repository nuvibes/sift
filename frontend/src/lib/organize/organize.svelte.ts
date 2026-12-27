/* The workbench: what is waiting, and taking a decision back. */

import { api } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { type ToastWords } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { recorded } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import { bandsOf, tabsFor, unsettledOf } from '$lib/organize/bands';

/* One thing to draw on a card. */
export type Preview = components['schemas']['PreviewView'];

/** One pile on the board. */
export type Queue = components['schemas']['QueueView'];

export type Board = components['schemas']['BoardView'];

/* The board, held between visits. Every wall keeps its rows in a store like this one, draws the
 * last answer immediately and replaces it when a fresh one lands. */
export class Held {
	found = $state<Board | null>(null);

	/* A request already in flight, so several screens asking together ask once. */
	#asking: Promise<Board> | null = null;

	/** Ask the server, and PUBLISH the ask while it is in flight. */
	async refresh(): Promise<Board> {
		const asking = board().then((answer) => {
			this.found = answer;
			this.#countLate(answer);
			return answer;
		});
		this.#asking = asking;
		try {
			return await asking;
		} finally {
			if (this.#asking === asking) this.#asking = null;
		}
	}

	/** Ask again for the queues one screen draws, and put their answers into the board as held. */
	async refreshOnly(names: readonly string[]): Promise<Board> {
		if (this.found === null || names.length === 0) return this.refresh();
		const answer = await board(names);
		const held = this.found ?? answer;
		const known = new Set(held.queues.map((one) => one.name));
		if (answer.queues.some((one) => !known.has(one.name))) return this.refresh();
		const fresh = new Map(answer.queues.map((one) => [one.name, one]));
		const merged: Board = {
			...held,
			queues: held.queues.flatMap((one) => {
				if (!names.includes(one.name)) return [one];
				const now = fresh.get(one.name);
				return now ? [now] : [];
			})
		};
		this.found = merged;
		return merged;
	}

	/** A decision moved the counts of the tabs `queue` stands among: said to be unknown, as before a
	 * first count, until they are asked for again. The old figures are wrong from here on. */
	async recount(queue: string): Promise<void> {
		const held = this.found;
		if (held === null) return;
		const tabs = tabsFor(held.queues, queue).map((one) => one.name);
		const names = tabs.length > 0 ? tabs : [queue];
		this.found = {
			...held,
			queues: held.queues.map((one) =>
				names.includes(one.name) ? { ...one, count: null, settled: false } : one
			)
		};
		try {
			await this.refreshOnly(names);
		} catch {
			// Unread: a tab without a number, never one with the wrong number.
		}
	}

	/* The board answers immediately with what it has; a card whose piles are still being counted asks
	 * for them on its own, apart from every other card, and is filled in when its answer lands. A
	 * card whose request fails keeps what it had. */
	#countLate(answer: Board): void {
		for (const band of bandsOf(answer.queues)) {
			for (const card of band.cards) {
				const late = unsettledOf(card);
				if (late.length === 0) continue;
				board(late).then(
					(fresh) => this.#fill(fresh),
					() => {}
				);
			}
		}
	}

	/* A card's own answer, put into the board as it is NOW: only a pile that is still waiting for
	 * its count is replaced, so a newer board that already brought it is never set back. */
	#fill(fresh: Board): void {
		const held = this.found;
		if (held === null) return;
		const now = new Map(fresh.queues.map((one) => [one.name, one]));
		const landed = (one: Queue) => (one.settled === false ? now.get(one.name) : undefined);
		if (!held.queues.some((one) => landed(one) !== undefined)) return;
		this.found = { ...held, queues: held.queues.map((one) => landed(one) ?? one) };
	}

	/** The board, if it is not already here. For a screen that NEEDS it but does not own it. */
	async ensure(): Promise<void> {
		if (this.found !== null) return;
		try {
			// Whatever is already in flight, from either half.
			await (this.#asking ?? this.refresh());
		} catch {
			// See above: a crumb that stays generic is not a failure worth telling anybody about.
		}
	}
}

export const heldBoard = new Held();

/** The board, or only the queues `only` names. */
export async function board(only?: readonly string[]): Promise<Board> {
	return only ? api.get<Board>('/workbench', { query: { only } }) : api.get<Board>('/workbench');
}

/** What taking one decision back did: whether anything went back, and how much of it. */
export type Undone = components['schemas']['UndoneView'];

export async function undo(id: string): Promise<Undone> {
	return api.post<Undone>(`/workbench/decisions/${encodeURIComponent(id)}/undo`, {});
}

/** The toast for an undo answer: `whole` when every act went back, `none` when nothing did. */
export function undoneLine(answer: Undone, whole: string, none: string): ToastWords {
	if (answer.pieces?.length) return answer.pieces;
	if (answer.said) return answer.said;
	return answer.undone ? whole : none;
}

/** That a decision was made, for anything drawing counts that a decision changes. */
class Answered {
	stamp = $state(0);

	/** Something was decided, or taken back. Anything showing a count should ask again. */
	changed(): void {
		this.stamp += 1;
		recorded.changed();
	}
}

export const answered = new Answered();

/** Take back one press's decisions, the newest first. Every one is tried; one refused fails all.
 * `back` is how many went back. */
async function undoAll(ids: readonly string[]): Promise<{ answer: Undone; back: number }> {
	const each: Undone[] = [];
	const refused: unknown[] = [];
	for (const id of [...ids].reverse()) {
		await undo(id).then(
			(one) => each.push(one),
			(error: unknown) => refused.push(error)
		);
	}
	if (refused.length > 0) throw refused[0];
	const back = each.filter((one) => one.undone);
	return { answer: back[0] ?? each[0], back: back.length };
}

/** Say what a decision did, and offer to take it back: one, or every one a press wrote. */
export function decided(
	message: ToastWords,
	decision: string | readonly string[] | null,
	/* `back` words how many decisions the Undo took back; without it several are counted. */
	options: { after?: () => void | Promise<void>; back?: (count: number) => ToastWords } = {}
): void {
	const ids = (typeof decision === 'string' ? [decision] : (decision ?? [])).filter(Boolean);
	answered.changed();
	toasts.show(message, {
		tone: 'success',
		action: ids.length
			? {
					label: 'Undo',
					run: () => {
						void (async () => {
							try {
								const { answer, back } = await undoAll(ids);
								toasts.show(
									back > 0 && options.back
										? options.back(back)
										: back > 0 && ids.length > 1
											? `${counted(back)} ${back === 1 ? 'decision is' : 'decisions are'} undone`
											: undoneLine(
													answer,
													'That decision is undone',
													'There was nothing left to undo'
												)
								);
								answered.changed();
								await options.after?.();
							} catch (error) {
								toasts.show("Sift couldn't undo that change", { tone: 'error', failure: error });
							}
						})();
					}
				}
			: undefined
	});
}
