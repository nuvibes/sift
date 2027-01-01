class AskAgain {
	open = $state(false);
	why = $state<string | null>(null);
	#answer: ((given: boolean) => void) | null = null;

	ask(why: string | null = null): Promise<boolean> {
		this.#answer?.(false);
		this.why = why;
		return new Promise((resolve) => {
			this.#answer = resolve;
			this.open = true;
		});
	}

	settle(given: boolean): void {
		const answer = this.#answer;
		this.#answer = null;
		this.open = false;
		answer?.(given);
	}
}

export const askAgain = new AskAgain();
