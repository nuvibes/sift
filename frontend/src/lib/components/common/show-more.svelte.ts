// SPDX-License-Identifier: AGPL-3.0-or-later
import { FIRST_FEW, stepFrom } from './first-few';

export interface Stepping {
	readonly shown: number;
	readonly total: number;
	more(): void | Promise<void>;
	fewer(): void;
}

export interface Fetched {
	held: () => number;
	fetch: (wanted: number) => Promise<void>;
}

export function nextStep(stepping: Pick<Stepping, 'shown' | 'total'>): number {
	return Math.max(0, Math.min(stepFrom(stepping.shown), stepping.total - stepping.shown));
}

export class FirstFew implements Stepping {
	#open = $state(FIRST_FEW);
	readonly #total: () => number;
	readonly #fetched?: Fetched;
	#press = 0;

	constructor(total: () => number, fetched?: Fetched) {
		this.#total = total;
		this.#fetched = fetched;
	}

	get total(): number {
		return this.#total();
	}

	get shown(): number {
		const read = this.#fetched ? this.#fetched.held() : this.total;
		return Math.min(this.#open, this.total, read);
	}

	of<T>(list: readonly T[]): T[] {
		return list.slice(0, this.shown);
	}

	more(): void | Promise<void> {
		const wanted = this.shown + stepFrom(this.shown);
		this.#press += 1;
		if (this.#fetched && this.#fetched.held() < Math.min(wanted, this.total)) {
			return this.#readTo(wanted, this.#fetched);
		}
		this.#open = wanted;
	}

	async #readTo(wanted: number, from: Fetched): Promise<void> {
		const press = this.#press;
		let before: number;
		do {
			before = from.held();
			await from.fetch(Math.min(wanted, this.total));
			if (press !== this.#press) return;
		} while (from.held() > before && from.held() < Math.min(wanted, this.total));
		this.#open = wanted;
	}

	fewer(): void {
		this.#press += 1;
		this.#open = FIRST_FEW;
	}
}

export class FirstFewEach {
	#open = $state<Record<string, number>>({});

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
				const shown = Math.min(open(), total());
				this.#open = { ...this.#open, [key]: shown + stepFrom(shown) };
			},
			fewer: () => {
				this.#open = { ...this.#open, [key]: FIRST_FEW };
			}
		};
	}
}
