// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Editing pane's words. ONE COPY MODULE PER PANE. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose how Sift saves GIFs you create, and the sizes Sift aims for when you compress a file.',
	cannotLoad: "Couldn't load these settings. Reload the page to try again.",
	gifs: 'GIFs',
	compression: 'Compression',
	compressionHelp:
		'Choose the size Sift aims for when you compress a file, so the copy fits where you send it.'
} as const;

export const SEARCHABLE: Searchable[] = [
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.gifs,
		section: 'editing',
		keywords: 'gif gifs animated make clip loop'
	},
	{
		name: COPY.compression,
		section: 'editing',
		keywords: 'compress compression smaller file size quality encode'
	}
];
