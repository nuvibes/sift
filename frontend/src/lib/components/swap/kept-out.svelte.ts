/*
 * Whether people, Sites or tags are kept out of swaps, asked as a menu reads it, for the Don't
 * swap row: the same shape as the enrichment holder beside the Don't enrich row.
 */

import { keptFromSwaps, type RefusalSubject, type SwapRefusal } from './swap';

export class SwapStanding {
	private readonly subject: RefusalSubject;
	private readonly asked = new Set<string>();
	/* What a press decided; a first answer that comes later does not change it. */
	private readonly pressed = new Set<string>();
	private held = $state<Record<string, boolean>>({});

	constructor(subject: RefusalSubject) {
		this.subject = subject;
	}

	/** Ask about one row, once. Safe to call from a template: nothing is written synchronously. */
	ask(id: string): void {
		if (this.asked.has(id)) return;
		this.asked.add(id);
		void keptFromSwaps(this.subject, id)
			.then((state) => {
				if (!this.pressed.has(id)) this.hold(state);
			})
			.catch(() => {
				// Unknown reads as not kept out: the row offers Don't swap, the safe word.
			});
	}

	/** Whether every one of these is kept out on its own row. Mixed reads as NOT. */
	allKeptOut(ids: readonly string[]): boolean {
		for (const id of ids) this.ask(id);
		return ids.length > 0 && ids.every((id) => this.held[id] === true);
	}

	/** What a press of the row just decided, put where the menu reads it. */
	mark(state: SwapRefusal | null): void {
		if (state) this.pressed.add(state.id);
		this.hold(state);
	}

	private hold(state: SwapRefusal | null): void {
		if (state) this.held[state.id] = state.kept_out_here;
	}
}
