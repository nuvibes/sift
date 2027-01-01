import type { ReadonlyURLSearchParams } from '$app/state';
import { ANCHOR, NEAR } from '$lib/grid/anchor';
import { emptyWallSays } from '$lib/components/shell/wall-words';

const POSITION: readonly string[] = [ANCHOR, NEAR];

export function questionIn(
	params: ReadonlyURLSearchParams,
	also: readonly string[] = []
): Record<string, string> {
	return Object.fromEntries(
		[...params].filter(([name]) => !POSITION.includes(name) && !also.includes(name))
	);
}

const NOT_A_FILTER: readonly string[] = ['q', 'sort', 'seed', 'offset', 'meaning', 'depth'];

export function filteredBy(question: Record<string, string>): boolean {
	return Object.keys(question).some((name) => !NOT_A_FILTER.includes(name));
}

const PLACE: readonly string[] = [...POSITION, 'offset'];

export function cleared(
	params: ReadonlyURLSearchParams,
	take: { words: boolean; filters: boolean },
	also: readonly string[] = []
): URLSearchParams {
	const kept = new URLSearchParams();
	for (const [name, value] of params) {
		const filter = name === 'depth' || (!NOT_A_FILTER.includes(name) && !also.includes(name));
		const gone = PLACE.includes(name) || (take.words && name === 'q') || (take.filters && filter);
		if (!gone) kept.append(name, value);
	}
	return kept;
}

export function bareWord(question: Record<string, string>): string {
	const word = (question.q ?? '').trim();
	const bare =
		word.length > 0 &&
		!word.includes(':') &&
		!word.includes('-') &&
		Object.keys(question).length === 1;
	return bare ? word : '';
}

export function emptyFolderSays(words: string, filters: boolean, looseOnly: boolean): string {
	if (words || filters) return emptyWallSays('files', words, filters, '');
	return looseOnly
		? 'This folder only contains other folders.'
		: "You don't have access to any files in this folder.";
}
