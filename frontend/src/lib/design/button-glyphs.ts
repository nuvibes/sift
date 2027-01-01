import type { IconName } from '$lib/design/icons';

export const ACTS: ReadonlyMap<string, readonly IconName[]> = new Map<string, readonly IconName[]>([
	['Add', ['add', 'person_add', 'cookie']],
	['Compress', ['compress']],
	['Copy', ['content_copy']],
	['Create', ['add', 'create_new_folder', 'gif_box']],
	['Delete', ['delete']],
	['Discard', ['remove']],
	['Download', ['download']],
	['Edit', ['edit']],
	['Export', ['publish']],
	['Import', ['upload']],
	['Merge', ['merge']],
	['Move', ['drive_file_move']],
	['Play', ['play_arrow', 'pause']],
	['Refresh', ['cached']],
	['Remove', ['close']],
	['Rename', ['edit_square']],
	['Restore', ['history']],
	['Resume', ['play_arrow']],
	['Save', ['save']],
	['Search', ['search']],
	['Share', ['group', 'download']],
	['Unhide', ['visibility']],
	['Undo', ['undo']]
]);

export function firstWord(words: string): string | null {
	return /^[A-Z][a-z]+/.exec(words.trim())?.[0] ?? null;
}

export function actGlyph(words: string, offered?: IconName): IconName | undefined {
	const word = firstWord(words);
	const allowed = word === null ? undefined : ACTS.get(word);
	if (allowed === undefined) return offered;
	return offered !== undefined && allowed.includes(offered) ? offered : allowed[0];
}
