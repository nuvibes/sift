// SPDX-License-Identifier: AGPL-3.0-or-later
/* One folder answering differently from the rest of the library: its words, and what somebody
 * can type to find it. */
import type { Searchable } from './search';
import { allNamed, type ToastPiece } from '$lib/components/common/toast-pieces';

export const COPY = {
	name: 'Folder-specific import settings',
	help: "Give one library folder its own import settings, such as no previews for a folder you'll soon empty.",
	heading: 'Folder-specific import settings',
	intro:
		'Give a library folder its own import settings when it needs something different from the rest. For example, skip previews in a scratch folder, or recognize faces in one folder and not in another.',
	pageHelp:
		'A setting left on Default uses your choice under Import tasks, in Settings > Tasks and Activity.',
	follow: 'Default',
	on: 'On',
	off: 'Off',
	follows: 'Default',
	none: 'No library folders yet. Each folder you add is listed here, so you can give it its own settings.',
	/** The settings a folder answers for itself: "On: Hover previews. Off: Read songs." */
	own: (on: readonly string[], off: readonly string[]) =>
		[on.length ? `On: ${on.join(', ')}.` : '', off.length ? `Off: ${off.join(', ')}.` : '']
			.filter(Boolean)
			.join(' '),
	/** The folder menu's entry on Folders, which opens that folder's page. */
	menu: 'Edit import settings',
	/** Where the group used to be, on Tasks: which folders answer for themselves, and a link. */
	pointer: {
		help: (n: number | null) =>
			n === 0
				? 'Every library folder uses the settings above.'
				: 'Give one library folder its own import settings, in Settings > Folders.',
		answering: (folders: readonly ToastPiece[]): ToastPiece[] => [
			...allNamed(folders),
			{ text: folders.length === 1 ? ' has its own settings.' : ' have their own settings.' }
		],
		link: 'Open'
	},
	/** What Show N more counts under the folders. */
	noun: 'library folders',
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
