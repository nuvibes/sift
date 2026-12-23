// SPDX-License-Identifier: AGPL-3.0-or-later
/* The dialogs open now, told by the one dialog (`Modal`): a tip stands aside while one covers what
 * the tip points at, and is drawn over the dialog its own control stands in. */
import { untrack } from 'svelte';

class Dialogs {
	#sheets = $state.raw<readonly Element[]>([]);

	/** A dialog opened; the call returned says it closed. */
	opened(sheet: Element): () => void {
		this.#sheets = [...untrack(() => this.#sheets), sheet];
		return () => {
			this.#sheets = untrack(() => this.#sheets).filter((one) => one !== sheet);
		};
	}

	/** Whether any dialog is open. */
	get open(): boolean {
		return this.#sheets.length > 0;
	}

	/** Whether an open dialog covers this control; one pointing at nothing is covered by any. */
	cover(anchor: Element | null): boolean {
		return this.#sheets.some((sheet) => !anchor || !sheet.contains(anchor));
	}
}

export const dialogs = new Dialogs();
