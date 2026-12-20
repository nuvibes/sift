// SPDX-License-Identifier: AGPL-3.0-or-later
/* Library folders: the words of Change location, and what somebody can type to find it. */
import type { Searchable } from './search';

/** The sentence under the Folders title. */
export const FOLDERS_LEDE =
	"Add a folder to your library, or scan, move or remove one you've added.";

export const COPY = {
	name: 'Change location',
	help: 'Point library folders at a copy of their files on another drive or NAS, keeping everything you added to them.',
	lede: 'Copy the files to the new place first, with any tool, keeping their dates if it can. Sift never copies, moves or deletes your files: keep the old copy until Sift has scanned the new place.',
	oldPlace: 'Old place',
	oldHelp: 'Where the library folders are now, or the folder they all sit in.',
	newPlace: 'New place',
	newHelp: 'Where the copy is. Every library folder keeps its place under it.',
	choose: 'Choose\u2026',
	notChosen: 'Not chosen yet',
	pickNew: 'Click the folder that holds the copy, or open one to choose a folder inside.',
	useNew: 'Use this folder',
	find: 'Find library folders',
	none: 'No library folder is in that place.',
	check: 'Check the new place',
	checking: 'Checking the new place',
	listed: (folders: number, files: number) =>
		`${folders.toLocaleString()} ${folders === 1 ? 'folder' : 'folders'} and ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'} listed`,
	opening: 'Opening a few files to compare them',
	cancel: 'Stop checking',
	close: 'Cancel',
	goOn: 'Go on without the missing files',
	change: 'Change location',
	changed: (count: number) =>
		count === 1 ? 'Sift is scanning the new place' : `Sift is scanning ${count} new places`,
	last: (count: number, from: string, to: string) =>
		`The last change moved ${count === 1 ? 'one library folder' : `${count} library folders`} from ${from} to ${to}.`,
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
