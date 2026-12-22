// SPDX-License-Identifier: AGPL-3.0-or-later
/* Library folders: the words of Change location, and what somebody can type to find it. */
import type { Searchable } from './search';

/** The sentence under the Folders title. */
export const FOLDERS_LEDE =
	"Choose which folders of photos and videos Sift imports, and scan, change or remove the ones you've added.";

export const COPY = {
	name: 'Change location',
	help: 'Tell Sift where your library folders are after you copy them to another drive, keeping your tags, ratings and People.',
	lede: "Change a library folder's location when you move its files to another drive or NAS, so Sift keeps their tags, ratings and People. Copy the files to the new location yourself first, because Sift doesn't copy, move or delete any file.",
	more: "Copy with any tool, keeping the files' dates if the tool can. Keep the old copy until Sift has scanned the new location.",
	oldPlace: 'Old location',
	oldHelp:
		'Where Sift looks for the files now. To change several library folders together, choose the folder that holds them all.',
	newPlace: 'New location',
	newHelp:
		'Where the copy of your library folders is. Every library folder keeps its own location inside this folder.',
	choose: 'Choose\u2026',
	notChosen: 'Not chosen yet',
	pickNew:
		'Click the folder that holds the copy of your files, or open a folder to choose one inside it.',
	useNew: 'Use this folder',
	find: 'Show library folders',
	none: "There's no library folder in the old location.",
	check: 'Check the new location',
	checking: 'Checking the new location',
	listed: (folders: number, files: number) =>
		`${folders.toLocaleString()} ${folders === 1 ? 'folder' : 'folders'} and ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'} found so far`,
	opening: "Opening a few files to check they're the same ones",
	cancel: 'Stop checking',
	close: 'Cancel',
	goOn: 'Go on without the missing files',
	change: 'Change location',
	changed: (count: number) =>
		count === 1 ? 'Sift is scanning the new location' : `Sift is scanning ${count} new locations`,
	last: (count: number, from: string, to: string) =>
		`The location of ${count === 1 ? 'one library folder' : `${count} library folders`} last changed from ${from} to ${to}.`,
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
