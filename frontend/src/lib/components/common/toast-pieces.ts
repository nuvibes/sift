import { counted } from '$lib/entity/entity-counts';
import type { HistoryPiece } from './history';

export type ToastPiece = Pick<HistoryPiece, 'text'> &
	Partial<Pick<HistoryPiece, 'kind' | 'id' | 'href' | 'lead'>> & { rest?: readonly ToastPiece[] };

export type ToastWords = string | readonly (string | ToastPiece)[];

export function thing(kind: string, id: string, text: string): ToastPiece {
	return { text, kind, id };
}

export function place(text: string, href: string): ToastPiece {
	return { text, kind: 'place', id: null, href };
}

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

const MOST_OPENED = 20;

export function filesNamed(
	files: readonly { id: string; name: string }[],
	total = files.length
): ToastPiece[] {
	return allNamed(
		files.map((one, at) =>
			one.name ? thing('asset', one.id, one.name) : { text: at === 0 ? 'A file' : 'a file' }
		),
		MOST_OPENED,
		total
	);
}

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

export function wordsOf(words: ToastWords): string {
	return typeof words === 'string'
		? words
		: words.map((one) => (typeof one === 'string' ? one : (one.lead ?? '') + one.text)).join('');
}
