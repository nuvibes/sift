// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each product is called, from the build sheet the Import tasks draw, for the page that lists
   the files a pass's products can't be made for. */
import { fetchBuildSheet } from '$lib/library/importing';

class LeftOut {
	/** Each product's name, by its key. */
	labels = $state<Record<string, string>>({});
	#reading: Promise<void> | null = null;

	read(): Promise<void> {
		this.#reading ??= fetchBuildSheet()
			.then((sheet) => {
				this.labels = Object.fromEntries(sheet.rows.map((row) => [row.key, row.label]));
			})
			.catch(() => {})
			.finally(() => (this.#reading = null));
		return this.#reading;
	}

	/** The products a pass names, with their names, for the page that lists their files. */
	named(keys: readonly string[]): { key: string; label: string }[] {
		return keys.map((key) => ({ key, label: this.labels[key] ?? key }));
	}
}

export const leftOut = new LeftOut();
