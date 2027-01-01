// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose the format for GIFs you create and the size Sift aims for when you compress a file.',
	cannotLoad: "Sift couldn't load these settings. Reload the page to try again.",
	gifs: 'GIFs',
	compression: 'Compression',
	compressionHelp: 'Choose the size Sift aims for when you compress a file.'
} as const;

export const SEARCHABLE: Searchable[] = [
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
