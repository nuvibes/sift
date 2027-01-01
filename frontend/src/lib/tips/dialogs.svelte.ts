// SPDX-License-Identifier: AGPL-3.0-or-later
import { untrack } from 'svelte';

interface Sheet {
	drawn: Element;
	asks: boolean;
}

class Dialogs {
	#sheets = $state.raw<readonly Sheet[]>([]);

	opened(sheet: Element): () => void {
		return this.#stands({ drawn: sheet, asks: true });
	}

	drawerOpened(sheet: Element): () => void {
		return this.#stands({ drawn: sheet, asks: false });
	}

	#stands(sheet: Sheet): () => void {
		this.#sheets = [...untrack(() => this.#sheets), sheet];
		return () => {
			this.#sheets = untrack(() => this.#sheets).filter((one) => one !== sheet);
		};
	}

	get open(): boolean {
		return this.#sheets.some((sheet) => sheet.asks);
	}

	cover(anchor: Element | null): boolean {
		const within = this.#sheets.findLastIndex((sheet) => sheet.drawn.contains(anchor));
		return within < this.#sheets.length - 1;
	}
}

export const dialogs = new Dialogs();
