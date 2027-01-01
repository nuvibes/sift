export class OneRead {
	#read: () => Promise<void>;
	#reading: Promise<void> | null = null;
	#again = false;

	constructor(read: () => Promise<void>) {
		this.#read = read;
	}

	ask(): Promise<void> {
		if (this.#reading) {
			this.#again = true;
			return this.#reading;
		}
		this.#reading = (async () => {
			try {
				do {
					this.#again = false;
					await this.#read();
				} while (this.#again);
			} finally {
				this.#reading = null;
			}
		})();
		return this.#reading;
	}

	again(): void {
		this.#again = true;
	}

	forget(): void {
		this.#again = false;
	}
}
