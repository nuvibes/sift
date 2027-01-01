// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';
import { allNamed, type ToastPiece } from '$lib/components/common/toast-pieces';

export const COPY = {
	name: 'Folder-specific import settings',
	help: 'Assign folder specific import settings.',
	heading: 'Folder-specific import settings',
	intro: 'Assign folder specific import settings.',
	pageHelp:
		'Folders set to Default use your settings from Import tasks in Settings > Tasks and Activity.',
	follow: 'Default',
	on: 'On',
	off: 'Off',
	follows: 'Default',
	none: 'No library folders yet.',
	own: (on: readonly string[], off: readonly string[]) =>
		[on.length ? `On: ${on.join(', ')}.` : '', off.length ? `Off: ${off.join(', ')}.` : '']
			.filter(Boolean)
			.join(' '),
	menu: 'Edit import settings',
	pointer: {
		help: (n: number | null) =>
			n === 0
				? 'Every library folder uses the settings above.'
				: 'Assign folder specific import settings in Settings > Folders.',
		answering: (folders: readonly ToastPiece[]): ToastPiece[] => [
			...allNamed(folders),
			{ text: folders.length === 1 ? ' has its own settings.' : ' have their own settings.' }
		],
		link: 'Open'
	},
	noun: 'library folders',
	edit: 'Edit',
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
