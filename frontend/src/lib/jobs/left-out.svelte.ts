// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each product is called, from the build sheet the Import tasks draw, for the page that lists
   the files a pass's products can't be made for. */
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { fetchBuildSheet } from '$lib/library/importing';

type Page = components['schemas']['AssetPageResponse'];

/* LIVE: followed by lib/jobs/TaskTable.svelte (count, as a task's own counts move on the jobs bell) */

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

	/* How many files several products' refusals are of, by what was asked. */
	#files = $state<Record<string, number>>({});

	/** How many files these counts by product are of, or null until `count` has answered: a file
	 * three products gave up on is one file. */
	files(refused: Readonly<Record<string, number>>): number | null {
		const counts = Object.values(refused);
		return counts.length < 2 ? (counts[0] ?? 0) : (this.#files[JSON.stringify(refused)] ?? null);
	}

	/** Ask for that number, once for each set of counts. */
	async count(refused: Readonly<Record<string, number>>): Promise<void> {
		if (this.files(refused) !== null) return;
		const q = Object.keys(refused)
			.map((key) => `left_out:${key}`)
			.join(' OR ');
		try {
			const { total } = await api.get<Page>('/assets', { query: { q, limit: 1 } });
			this.#files[JSON.stringify(refused)] = total;
		} catch {
			// Unsaid until the page is read again: a wrong number is worse than none.
		}
	}

	/** The products a pass names, with their names, for the page that lists their files. */
	named(keys: readonly string[]): { key: string; label: string }[] {
		return keys.map((key) => ({ key, label: this.labels[key] ?? key }));
	}
}

export const leftOut = new LeftOut();
