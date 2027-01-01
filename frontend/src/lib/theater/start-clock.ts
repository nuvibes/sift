// SPDX-License-Identifier: AGPL-3.0-or-later

export class StartClock {
	#file: string | null = null;
	#from: number | null = null;
	#spoiled = false;

	constructor(private readonly now: () => number = () => performance.now()) {}

	shown(file: string, held: boolean): void {
		this.#file = file;
		this.#from = held ? null : this.now();
		this.#spoiled = document.visibilityState !== 'visible';
	}

	held(holding: boolean): void {
		if (this.#file === null) return;
		if (holding) this.#from = null;
		else this.#from ??= this.now();
	}

	hidden(): void {
		this.#spoiled = true;
	}

	playing(file: string): number | null {
		if (file !== this.#file) return null;
		const from = this.#from;
		const spoiled = this.#spoiled;
		this.#file = null;
		if (from === null || spoiled) return null;
		return Math.max(0, Math.round(this.now() - from));
	}
}
