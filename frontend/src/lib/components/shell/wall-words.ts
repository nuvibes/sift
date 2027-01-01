import { goto } from '$app/navigation';
import type { ReadonlyURL } from '$app/state';
import { ANCHOR, NEAR } from '$lib/grid/anchor';

export const WORDS = 'q';

export const LOOP_WORDS = 'called';
export const FACES_WORDS = 'who';

export function wordsIn(url: ReadonlyURL, name: string = WORDS): string {
	return (url.searchParams.get(name) ?? '').trim();
}

export function addressWith(url: ReadonlyURL, typed: string, name: string = WORDS): string | null {
	const wanted = typed.trim();
	if (wanted === wordsIn(url, name)) return null;
	const next = new URLSearchParams(url.search);
	if (wanted) next.set(name, wanted);
	else next.delete(name);
	for (const position of [ANCHOR, NEAR, 'offset']) next.delete(position);
	const search = next.toString();
	return `${url.pathname}${search ? `?${search}` : ''}`;
}

export class WallWords {
	#ours: string | null = null;
	readonly #name: string;

	constructor(name: string = WORDS) {
		this.#name = name;
	}

	write(url: ReadonlyURL, typed: string): boolean {
		const next = addressWith(url, typed, this.#name);
		if (next === null) return false;
		this.#ours = typed.trim();
		void goto(next, { replace: true, reset: false });
		return true;
	}

	echoed(words: string): boolean {
		const ours = this.#ours === words;
		this.#ours = null;
		return ours;
	}
}

export function emptyWallSays(
	plural: string,
	words: string,
	filtered: boolean,
	otherwise: string
): string {
	if (words && filtered) return `No ${plural} match "${words}" with these filters.`;
	if (words) return `No ${plural} match "${words}".`;
	if (filtered) return `No ${plural} match these filters.`;
	return otherwise;
}

export function clearWallSays(words: string, filtered: boolean): string {
	if (words && filtered) return 'Clear the search and filters';
	return words ? 'Clear the search' : 'Clear the filters';
}
