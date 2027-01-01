export interface Reading {
	latest(): boolean;
	settle<Answer>(ask: () => Promise<Answer>, take: (answer: Answer) => void): Promise<void>;
}

export class Reads {
	#begun = 0;
	#written = 0;

	wrote(): void {
		this.#written += 1;
	}

	begin(): Reading {
		const mine = ++this.#begun;
		const latest = () => mine === this.#begun;
		return {
			latest,
			settle: async (ask, take) => {
				for (;;) {
					const written = this.#written;
					const answer = await ask();
					if (!latest()) return;
					if (written !== this.#written) continue;
					take(answer);
					return;
				}
			}
		};
	}
}
