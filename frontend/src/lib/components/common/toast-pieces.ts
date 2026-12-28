/* What a toast says, as runs: the shape a History line is drawn from (`HistorySentence`). Apart
 * from the toast store so a test that stands in for the store still builds real pieces. */
import { counted } from '$lib/entity/entity-counts';
import type { HistoryPiece } from './history';

/** One run: plain words, or a thing by its kind and id. One with a `rest` opens it in place. */
export type ToastPiece = Pick<HistoryPiece, 'text'> &
	Partial<Pick<HistoryPiece, 'kind' | 'id' | 'href' | 'lead'>> & { rest?: readonly ToastPiece[] };

/** What a toast says: plain words, or its runs in order (a bare string in the list is words). */
export type ToastWords = string | readonly (string | ToastPiece)[];

/** A thing a toast names, by its kind and id: a person, a Site, a folder, a file. */
export function thing(kind: string, id: string, text: string): ToastPiece {
	return { text, kind, id };
}

/** A place in the app a toast names (`Activity`, a Settings row), by its address. */
export function place(text: string, href: string): ToastPiece {
	return { text, kind: 'place', id: null, href };
}

/** A run with every field the drawing reads (`HistorySentence`). */
export function pieceOf(one: string | ToastPiece): HistoryPiece {
	const run: ToastPiece = typeof one === 'string' ? { text: one } : one;
	return {
		text: run.text,
		kind: run.kind ?? null,
		id: run.id ?? null,
		href: run.href ?? null,
		gone: false,
		rest: (run.rest ?? []).map(pieceOf),
		lead: run.lead ?? ''
	};
}

/** The most names the press after the first one opens onto: a toast is small. */
const MOST_OPENED = 20;

/** Files by name: "a.mp4", "a.mp4 and b.mp4", or "a.mp4 and 4 more" of `total`, the rest a press away. */
export function filesNamed(
	files: readonly { id: string; name: string }[],
	total = files.length
): ToastPiece[] {
	/* A file with no name to show is one this user cannot open. */
	return allNamed(
		files.map((one, at) =>
			one.name ? thing('asset', one.id, one.name) : { text: at === 0 ? 'A file' : 'a file' }
		),
		MOST_OPENED,
		total
	);
}

/** Things by name, folded as `filesNamed` folds files; `most` is how many the press opens onto. */
export function allNamed(
	things: readonly (string | ToastPiece)[],
	most: number = Infinity,
	total = things.length
): ToastPiece[] {
	const named = things.map((one) => (typeof one === 'string' ? { text: one } : one));
	const count = Math.max(total, named.length);
	if (count < 3 && count === named.length)
		return named.flatMap((one, at) => (at ? [{ text: ' and ' }, one] : [one]));
	const [first, ...others] = named;
	const opened = others.slice(0, most);
	const unsaid = count - 1 - opened.length;
	if (unsaid > 0) opened.push({ text: `${counted(unsaid)} more` });
	const rest = opened.flatMap((one, at) => [
		{ text: at === opened.length - 1 ? ' and ' : ', ' },
		one
	]);
	return [first, { text: `${counted(count - 1)} more`, lead: ' and ', rest }];
}

/** What a toast says of an act just undone: its History line after "Undone: ", as the server words
 * the line the Undo leaves. Its things are named and not linked, as on the undone line itself: what
 * the act made may have gone with it. */
export function undoneOf(line: {
	pieces?: readonly HistoryPiece[];
	what?: string | null;
}): ToastPiece[] {
	const unlinked = (one: HistoryPiece): ToastPiece => ({
		text: one.text,
		lead: one.lead,
		rest: one.rest.map(unlinked)
	});
	const said: ToastPiece[] = line.pieces?.length
		? line.pieces.map(unlinked)
		: [{ text: line.what ?? '' }];
	return wordsOf(said) ? [{ text: 'Undone: ' }, ...said] : [{ text: 'Undone' }];
}

/** The words a toast says, its runs joined: what a screen reader is handed, and a test reads. */
export function wordsOf(words: ToastWords): string {
	return typeof words === 'string'
		? words
		: words.map((one) => (typeof one === 'string' ? one : (one.lead ?? '') + one.text)).join('');
}
