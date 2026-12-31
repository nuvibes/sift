// SPDX-License-Identifier: AGPL-3.0-or-later
/* Library folders: the words of Change location, and what somebody can type to find it. */
import { allNamed, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { Searchable } from './search';

/** The sentence under the Folders title. */
export const FOLDERS_LEDE = 'Choose which folders containing your media Sift imports from.';

export const COPY = {
	name: 'Change location',
	help: "Update a library folder's location after you copy it to another drive. Your files keep their Tags, ratings and People.",
	lede: "Change a library folder's location when you move its files to another drive or NAS so Sift keeps their Tags, ratings and People. Copy the files to the new location first. Sift doesn't move them.",
	more: 'You can use any app to copy the files. Keep their original dates if you can. Keep the old copy until Sift scans the new location.',
	oldPlace: 'Old location',
	oldHelp:
		'The folder Sift uses now. To change several library folders at the same time, choose the folder that contains all of them.',
	newPlace: 'New location',
	newHelp: 'The folder that contains your copied library folders.',
	choose: 'Choose\u2026',
	notChosen: 'Not chosen yet',
	pickNew: "Select folders until you're in the one that holds the copy of your files.",
	useNew: 'Use this folder',
	find: 'Show library folders',
	none: "There aren't any library folders in the old location.",
	check: 'Check the new location',
	checking: 'Checking the new location',
	listed: (folders: number, files: number) =>
		`${folders.toLocaleString()} ${folders === 1 ? 'folder' : 'folders'} and ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'} found so far`,
	opening: 'Opening a few files to make sure they match',
	cancel: 'Stop checking',
	close: 'Cancel',
	goOn: 'Continue without the missing files',
	change: 'Change location',
	/** Each folder by name, more than two folded behind the first. */
	changed: (folders: readonly (string | ToastPiece)[]): ToastPiece[] => [
		{ text: 'Sift is scanning ' },
		...allNamed(folders),
		{ text: folders.length === 1 ? ' at its new location' : ' at their new locations' }
	],
	last: (folders: readonly (string | ToastPiece)[], from: string, to: string): ToastPiece[] => [
		{ text: `The location of ` },
		...allNamed(folders),
		{ text: ` last changed from ${from} to ${to}.` }
	],
	/** A folder the last change named that has since been removed from Sift. */
	removed: 'a library folder you removed',
	undo: 'Undo'
};

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.name,
		section: 'library',
		help: COPY.help,
		keywords: 'move library another drive nas disk share storage new path moved relocate copy undo'
	}
];
