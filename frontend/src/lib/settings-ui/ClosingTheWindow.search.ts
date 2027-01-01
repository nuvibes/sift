// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const KEEP_RUNNING = {
	name: 'Keep Sift running when the window is closed',
	help: 'Continue scanning, downloading and sharing after you close the window. Sift stays in the notification area.'
};

export const SEARCHABLE: Searchable[] = [
	{
		...KEEP_RUNNING,
		key: 'general.closing_the_window',
		section: 'general',
		keywords:
			'tray notification area close quit background minimise minimize system tray exit this device'
	},
	{
		name: 'Closing the window',
		section: 'general',
		keywords: 'close window tray keep running quit exit background'
	}
];
