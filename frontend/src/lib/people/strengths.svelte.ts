import { referenceStrengths, type ReferenceStrengths } from './faces.svelte';

export class PickerStrengths {
	now = $state<ReferenceStrengths | null>(null);
	#reading = false;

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
