class Watching {
	#running = $state(0);

	get anything(): boolean {
		return this.#running > 0;
	}

	started(): void {
		this.#running += 1;
	}

	stopped(): void {
		if (this.#running > 0) this.#running -= 1;
	}
}

export const watching = new Watching();
