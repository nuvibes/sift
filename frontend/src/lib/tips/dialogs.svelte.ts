// SPDX-License-Identifier: AGPL-3.0-or-later
/* The sheets open over the page now, oldest first, told by the one dialog (`Modal`) and by a drawer
 * over the page (`Drawer`): a tip stands aside while one covers what the tip points at, and is
 * drawn over the sheet its own control stands in. */
import { untrack } from 'svelte';

interface Sheet {
	drawn: Element;
	/** A dialog holds the keys of the page behind it; a drawer does not. */
	asks: boolean;
}

class Dialogs {
	#sheets = $state.raw<readonly Sheet[]>([]);

	/** A dialog opened; the call returned says it closed. */
	opened(sheet: Element): () => void {
		return this.#stands({ drawn: sheet, asks: true });
	}

	/** A drawer opened over the page; the call returned says it closed. */
	drawerOpened(sheet: Element): () => void {
		return this.#stands({ drawn: sheet, asks: false });
	}

	#stands(sheet: Sheet): () => void {
		this.#sheets = [...untrack(() => this.#sheets), sheet];
		return () => {
			this.#sheets = untrack(() => this.#sheets).filter((one) => one !== sheet);
		};
	}

	/** Whether any dialog is open. */
	get open(): boolean {
		return this.#sheets.some((sheet) => sheet.asks);
	}

	/** Whether a sheet covers this control: one opened after the sheet it stands in, or any sheet
	 * for a control in none of them. One pointing at nothing is covered by any. */
	cover(anchor: Element | null): boolean {
		const within = this.#sheets.findLastIndex((sheet) => sheet.drawn.contains(anchor));
		return within < this.#sheets.length - 1;
	}
}

export const dialogs = new Dialogs();
