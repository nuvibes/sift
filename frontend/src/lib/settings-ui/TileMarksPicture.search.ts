// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const TILE_MARKS = {
	name: 'Marks on a tile',
	help: 'Choose which icons show on a file, and when.'
};

export const SEARCHABLE: Searchable[] = [
	{
		...TILE_MARKS,
		key: 'appearance.tile_marks',
		section: 'appearance',
		keywords: 'badges icons corners heart stars rating overlay hover always never what a tile shows'
	}
];
