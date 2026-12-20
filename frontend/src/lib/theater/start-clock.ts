// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * How long a cell's video took to start: from its poster on screen, or from a hold let go, to its
 * first `playing`. Once per file put on screen; a tab hidden meanwhile is throttled by the browser,
 * so that start is dropped, and a stall later is not a start.
 */

export class StartClock {
	#file: string | null = null;
	/** When the clock started, or null while a hold stops it. */
	#from: number | null = null;
	#spoiled = false;

	constructor(private readonly now: () => number = () => performance.now()) {}

	/** A file's poster is on screen in the cell. */
	shown(file: string, held: boolean): void {
		this.#file = file;
		this.#from = held ? null : this.now();
		this.#spoiled = document.visibilityState !== 'visible';
	}

	/** A hold came or went: waiting for a person to let go is not starting. */
	held(holding: boolean): void {
		if (this.#file === null) return;
		if (holding) this.#from = null;
		else this.#from ??= this.now();
	}

	/** The tab was hidden. */
	hidden(): void {
		this.#spoiled = true;
	}

	/** The element said `playing`: the milliseconds, once, or null. */
	playing(file: string): number | null {
		if (file !== this.#file) return null;
		const from = this.#from;
		const spoiled = this.#spoiled;
		this.#file = null;
		if (from === null || spoiled) return null;
		return Math.max(0, Math.round(this.now() - from));
	}
}
