// SPDX-License-Identifier: AGPL-3.0-or-later
/* Where Sift keeps its own files, and where a file saved out of Sift lands: the words, and what
 * somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	name: 'Sift data',
	help: "Move Sift's own data, not your media, to a larger or faster drive. Sift becomes unavailable during the move.",
	library: {
		label: 'Your library',
		help: (folder: string) =>
			`Sift's database. Back up this folder, because Sift can't generate its contents again. ${folder}`
	},
	generated: {
		label: 'Generated files',
		help: (folder: string) =>
			`Thumbnails, hover previews and transcoded copies. If you delete this folder, Sift generates them again. ${folder}`
	},
	move: 'Move both folders',
	/* In place of a size not measured yet. */
	measuring: 'Measuring',
	moving: 'Moving Sift data',
	moved: 'Sift is using the new folder',
	/* Said when a search or a link lands on either block from a browser, which draws neither. */
	inTheApp: 'Use the Sift app to choose where Sift keeps its data and saves files to.',
	/* The two folders of the computer running Sift, from another computer. */
	server: {
		help: (machine: string | null) =>
			`Move Sift's own data, not your media, to another drive on ${machine ?? 'the computer running Sift'}. Sift becomes unavailable during the move.`,
		title: 'Move Sift data',
		pickerHelp:
			'Open an empty folder on the computer running Sift, then click Move both folders here.',
		here: 'Move both folders here',
		moving: (machine: string | null) =>
			`Moving Sift's data on ${machine ?? 'the computer running it'}. Sift opens again when it's done.`,
		lastFailed: (reason: string | null) =>
			reason === null ? "The last move didn't finish." : `The last move didn't finish. ${reason}`,
		cannot:
			"Sift didn't receive the request to move its data. Check your connection, then try again.",
		slow: 'Sift is still moving its data, which can take a while for a large library. Reload this page in a few minutes.'
	},
	saveFolder: {
		name: 'Saved files',
		lede: 'Choose where Sift saves files when you press Ctrl+S or use Save to device.',
		label: 'Save files to',
		help: 'The default is your Downloads folder. This only applies to this device.',
		disclosure: "If this folder doesn't exist anymore, Sift uses your Downloads folder.",
		choose: 'Choose',
		reset: 'Reset to Downloads'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.name,
		key: 'library.storage_folders',
		section: 'library',
		help: COPY.help,
		keywords:
			"storage location move disk drive space thumbnails previews database path where sift's files are kept"
	},
	{
		name: COPY.saveFolder.label,
		key: 'library.save_folder',
		section: 'library',
		help: COPY.saveFolder.help,
		keywords: 'save to device ctrl+s saved files folder location keep a copy export'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.library.label,
		section: 'library',
		keywords: 'your library folders where files are'
	},
	{
		name: COPY.generated.label,
		section: 'library',
		keywords: 'generated files thumbnails previews cache where'
	},
	{
		name: 'Saved files',
		section: 'library',
		keywords: 'saved files screenshots clips save folder'
	}
];
