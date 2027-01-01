import { untrack } from 'svelte';

import { readTo } from '$lib/api/read-to';
import { knownPeople, type KnownPerson } from '$lib/people/faces.svelte';
import { FirstFew } from '$lib/components/common/show-more.svelte';

const KNOWN_PAGE = 50;

export class KnownList {
	people = $state<KnownPerson[]>([]);
	total = $state(0);
	shareable = $state(0);
	loaded = $state(false);
	failed = $state(false);
	declined = $state<string | null>(null);
	readonly steps = new FirstFew(() => this.total, {
		held: () => this.people.length,
		fetch: () => this.#read(this.#for, this.people.length, KNOWN_PAGE)
	});
	readonly onPage = $derived(this.steps.of(this.people));

	#for = '';
	#ask: AbortController | null = null;

	async read(words: string): Promise<void> {
		const held = untrack(() => {
			if (words !== this.#for) this.steps.fewer();
			return words === this.#for ? this.people.length : 0;
		});
		await this.#read(words, 0, Math.max(KNOWN_PAGE, held));
	}

	async #read(words: string, from: number, count: number): Promise<void> {
		this.#ask?.abort();
		const ask = new AbortController();
		this.#ask = ask;
		try {
			const answer = await readTo(
				(offset, limit) => knownPeople(words, ask.signal, { limit, offset }),
				(one) => one.id,
				from + count,
				{ from }
			);
			if (ask.signal.aborted) return;
			this.people = from === 0 ? answer.items : [...this.people, ...answer.items];
			this.total = answer.total;
			this.shareable = answer.shareable;
			this.declined = answer.declined ?? null;
			this.loaded = true;
			this.failed = false;
			this.#for = words;
		} catch {
			if (ask.signal.aborted) return;
			this.loaded = false;
			this.failed = true;
		}
	}
}
