/*
 * The password asked again before a risky change made from outside the home network. The API
 * client waits on `ask`; the one dialog in the layout answers it.
 */

class AskAgain {
	open = $state(false);
	/** Why it is asked, where the asker says; else the dialog's own sentence. */
	why = $state<string | null>(null);
	#answer: ((given: boolean) => void) | null = null;

	/** True once the password was accepted, false when the dialog was closed without it. */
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
