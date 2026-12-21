// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * How far a long list is open: the first few, then the next few on each press of "Show N more",
 * and back to the first few on "Show fewer". `ShowMore` draws the presses; this holds the count.
 * The step is `FIRST_FEW` and nothing else, so every list keeps one promise.
 */
import { FIRST_FEW } from './first-few';

/** What `ShowMore` presses: how many are drawn, of how many, and the two acts. */
export interface Stepping {
	readonly shown: number;
	readonly total: number;
	more(): void | Promise<void>;
	fewer(): void;
}

/** A list read from the server a page at a time: what is held so far, and how to read further. */
export interface Fetched {
	held: () => number;
	fetch: () => Promise<void>;
}

/** How many the next press of "Show N more" adds: a step, or what is left when that is fewer. */
export function nextStep(stepping: Pick<Stepping, 'shown' | 'total'>): number {
	return Math.max(0, Math.min(FIRST_FEW, stepping.total - stepping.shown));
}

export class FirstFew implements Stepping {
	#open = $state(FIRST_FEW);
	readonly #total: () => number;
	readonly #fetched?: Fetched;

	/** `total` is how many the list holds; `fetched` where only some are read yet. */
	constructor(total: () => number, fetched?: Fetched) {
		this.#total = total;
		this.#fetched = fetched;
	}

	get total(): number {
		return this.#total();
	}

	/** How many are drawn: never more than the list holds, nor than is read yet. */
	get shown(): number {
		const read = this.#fetched ? this.#fetched.held() : this.total;
		return Math.min(this.#open, this.total, read);
	}

	/** The rows to draw, from the whole list (or as much of it as is read). */
	of<T>(list: readonly T[]): T[] {
		return list.slice(0, this.shown);
	}

	/** Opens the next few at once, or once the page holding them is read. */
	more(): void | Promise<void> {
		const wanted = this.shown + FIRST_FEW;
		if (this.#fetched && this.#fetched.held() < Math.min(wanted, this.total)) {
			return this.#fetched.fetch().then(() => {
				this.#open = wanted;
			});
		}
		this.#open = wanted;
	}

	fewer(): void {
		this.#open = FIRST_FEW;
	}
}

/** One `FirstFew` per key, for a screen of several lists side by side (a column each). */
export class FirstFewEach {
	#open = $state<Record<string, number>>({});

	/** The stepping of one list, `total` read each time it is asked. */
	of(key: string, total: () => number): Stepping {
		const open = (): number => this.#open[key] ?? FIRST_FEW;
		return {
			get total() {
				return total();
			},
			get shown() {
				return Math.min(open(), total());
			},
			more: () => {
				this.#open = { ...this.#open, [key]: Math.min(open(), total()) + FIRST_FEW };
			},
			fewer: () => {
				this.#open = { ...this.#open, [key]: FIRST_FEW };
			}
		};
	}
}
