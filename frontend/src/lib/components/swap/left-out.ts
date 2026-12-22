// SPDX-License-Identifier: AGPL-3.0-or-later
/* What keeps a file out of a swap, said by name: the file's own mark, or the mark on what the file
 * is filed under. The figure above Start, the list it opens and the walls' toast all say it here. */
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import type { KeptOutFile } from './wire';

type Mark = 'local' | 'swap';
type Keeper = KeptOutFile['by'][number];
/* The file's own mark, and what above the file carries one. */
type Reasons = Pick<KeptOutFile, 'by'> & { mark?: Mark | null };

const MARKED: Record<Mark, string> = { local: 'kept local', swap: 'kept out of swaps' };
/* What stands before each kind's name, and what one is called where its name can't be shown. */
const KEEPERS: Record<Keeper['kind'], [before: string, unnamed: string]> = {
	person: ['', 'a person'],
	tag: ['the tag ', 'a tag'],
	site: ['the Site ', 'a Site'],
	folder: ['the folder ', 'a folder']
};

function keeperWords(one: Keeper): ToastPiece[] {
	const under = one.kind === 'folder' ? 'in ' : 'filed under ';
	const [before, unnamed] = KEEPERS[one.kind];
	const which = `, ${one.kind === 'person' ? 'who' : 'which'} is ${MARKED[one.mark]}`;
	return one.id && one.name
		? [{ text: under + before }, thing(one.kind, one.id, one.name), { text: which }]
		: [{ text: under + unnamed + which }];
}

/** Every reason, each to be read after "the file is": two are both said, of more the first is and
 *  a press opens the others. Empty where nothing here says why. */
function reasonPieces(file: Reasons): ToastPiece[] {
	const reasons = [
		...(file.mark ? [[{ text: MARKED[file.mark] }]] : []),
		...file.by.map(keeperWords)
	];
	const [first = [], ...others] = reasons;
	if (others.length === 0) return first;
	const and = file.mark ? ' and is ' : ', and is ';
	if (others.length === 1) return [...first, { text: and }, ...others[0]];
	const rest = others.flatMap((one, at) => [
		{ text: at === others.length - 1 ? ', and is ' : ', is ' },
		...one
	]);
	const lead = file.mark ? ' and for ' : ', and for ';
	return [...first, { text: `${counted(others.length)} more reasons`, lead, rest }];
}

/** "a.mp4 isn't offered, because the file is filed under Ada Byron, who is kept local". */
export function leftOutPieces(named: string | ToastPiece, file: Reasons): (string | ToastPiece)[] {
	const reasons = reasonPieces(file);
	return reasons.length > 0
		? [named, " isn't offered, because the file is ", ...reasons]
		: [named, " isn't offered in a swap"];
}

/** A left-out file by name, as a link, or `unnamed` where its name can't be shown. */
export function namedFile(file: KeptOutFile, unnamed = 'A file'): string | ToastPiece {
	return file.id && file.name ? thing('asset', file.id, file.name) : unnamed;
}
