// SPDX-License-Identifier: AGPL-3.0-or-later
/* One folder answering differently from the rest of the library: its words, and what somebody
 * can type to find it. */
import type { Searchable } from './search';
import { counted } from '$lib/entity/entity-counts';

export const COPY = {
	name: 'Folder-specific import settings',
	help: 'Give one library folder its own settings, or let it follow the default.',
	heading: 'Folder-specific import settings',
	intro:
		"Any folder can have its own settings. For example, a scratch folder that never needs previews, or one library where faces are recognized and another where they aren't.",
	pageHelp:
		'A setting left on Follow the default uses the one under Import tasks, on Tasks and Activity.',
	follow: 'Follow the default',
	on: 'On',
	off: 'Off',
	follows: 'Follows the default',
	none: "No library folders yet. Add one, and it's listed here with its own settings.",
	own: (n: number) => `${counted(n)} ${n === 1 ? 'setting' : 'settings'} of its own`,
	/** The folder menu's entry on Folders, which opens that folder's page. */
	menu: 'Edit import settings',
	/** Where the group used to be, on Tasks: how many folders answer for themselves, and a link. */
	pointer: {
		help: (n: number | null) => {
			if (n === null) return 'Give one library folder its own import settings, on Folders.';
			if (n === 0) return 'Every library folder follows the settings above.';
			return `${counted(n)} ${n === 1 ? 'library folder has' : 'library folders have'} settings of their own, set on Folders.`;
		},
		link: 'Open'
	},
	/** The fold the folders wait behind, so the pane reads as its own rows first: how many, as
	 *  every fold on a pane says ("Show all 26 Sites"). */
	fold: (n: number) =>
		n === 1 ? 'Show the library folder' : `Show all ${counted(n)} library folders`,
	edit: 'Edit',
	/** The Edit button's accessible name: one per folder, so a screen reader can tell them apart. */
	editNamed: (folder: string) => `Edit ${folder}`
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.name,
		key: 'importing.folders',
		section: 'library',
		help: COPY.help,
		keywords:
			'folder root per-folder override exclude skip only this library scratch different answer'
	}
];
