// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const LINKS_OPEN_IN = {
	name: 'Open links in',
	help: 'Choose which browser the Sift app opens links in.'
};

export const SEARCHABLE: Searchable[] = [
	{
		...LINKS_OPEN_IN,
		key: 'general.links_open_in',
		section: 'general',
		keywords: 'browser default chrome firefox edge external link'
	},
	{
		name: 'Links',
		section: 'general',
		keywords: 'links open browser app external'
	}
];
