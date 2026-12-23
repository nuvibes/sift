/*
 * Everybody's reference counts, read as a picker first opens: its rows are all that draw them, and
 * the count walks every named face, so no wall waits for it or shares its connections with it.
 */
import { referenceStrengths, type ReferenceStrengths } from './faces.svelte';

export class PickerStrengths {
	now = $state<ReferenceStrengths | null>(null);
	#reading = false;

	/** Once for the screen, not per keystroke. A failure says nothing; the next picker asks again. */
	async read(): Promise<void> {
		if (this.now || this.#reading) return;
		this.#reading = true;
		try {
			this.now = await referenceStrengths();
		} catch {
			this.now = null;
		} finally {
			this.#reading = false;
		}
	}
}
