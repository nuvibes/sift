/*
 * Who Sift can already recognize, as Settings > Faces lists them: searched by name, re-read on
 * every keystroke, and asked a page at a time. A library can know thousands of People, so only
 * the page on screen is kept; the server counts everyone matching and the ones the export can
 * carry.
 */
import { knownPeople, type KnownPerson } from '$lib/people/faces.svelte';
import type { PagerProps } from '$lib/components/common/Pager.svelte';

const KNOWN_PAGE = 50;

/** Where the last page of this many begins. */
function lastPage(total: number): number {
	return Math.max(0, Math.ceil(total / KNOWN_PAGE) - 1) * KNOWN_PAGE;
}

export class KnownList {
	/** The page on screen. */
	people = $state<KnownPerson[]>([]);
	/** The server's count of everyone matching. */
	total = $state(0);
	/** Of everyone matching, the ones the export carries (the server's count). */
	shareable = $state(0);
	loaded = $state(false);
	failed = $state(false);
	/** The server's sentence while recognition is off. */
	declined = $state<string | null>(null);
	/** Where the page on screen begins. */
	at = $state(0);

	readonly onPage = $derived(this.people);
	readonly paged = $derived(this.total > KNOWN_PAGE);

	/** The numbered pager under the list: each move asks the server for that page. */
	readonly pager: PagerProps = $derived.by(() => {
		const total = this.total;
		return {
			offset: this.at,
			shown: this.people.length,
			total,
			noun: 'people',
			one: 'person',
			perPage: KNOWN_PAGE,
			onfirst: () => this.#go(0),
			onprevious: () => this.#go(Math.max(0, this.at - KNOWN_PAGE)),
			onnext: () => this.#go(Math.min(this.at + KNOWN_PAGE, lastPage(total))),
			onlast: () => this.#go(lastPage(total)),
			onjump: (position: number) =>
				this.#go(Math.floor(Math.max(0, position - 1) / KNOWN_PAGE) * KNOWN_PAGE)
		};
	});

	#for = '';
	#ask: AbortController | null = null;

	/** Read who matches these words. A keystroke stops the read the one before it started. A new
	 * search starts at its first page; the same one read again keeps its place. */
	async read(words: string): Promise<void> {
		await this.#read(words, words === this.#for ? this.at : 0);
	}

	#go(at: number): Promise<void> {
		return this.#read(this.#for, at);
	}

	async #read(words: string, at: number): Promise<void> {
		this.#ask?.abort();
		const ask = new AbortController();
		this.#ask = ask;
		try {
			let answer = await knownPeople(words, ask.signal, { limit: KNOWN_PAGE, offset: at });
			// A list that shrank under the page on screen shows its last page instead.
			if (at > 0 && answer.items.length === 0 && answer.total > 0) {
				at = lastPage(answer.total);
				answer = await knownPeople(words, ask.signal, { limit: KNOWN_PAGE, offset: at });
			}
			if (ask.signal.aborted) return;
			this.people = answer.items;
			this.total = answer.total;
			this.shareable = answer.shareable;
			this.declined = answer.declined ?? null;
			this.loaded = true;
			this.failed = false;
			this.at = at;
			this.#for = words;
		} catch {
			if (ask.signal.aborted) return;
			this.loaded = false;
			this.failed = true;
		}
	}
}
