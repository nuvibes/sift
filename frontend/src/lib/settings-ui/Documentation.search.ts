// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Documentation pane's words, and what somebody can type to find it. */
import type { Searchable } from './search';

export const COPY = {
	contents: 'Documentation',
	missing: "That page isn't available in this version of the documentation.",
	failed: "Sift couldn't load the documentation. Reload the page to try again."
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: 'Documentation',
		section: 'documentation',
		help: "Read Sift's documentation without an internet connection.",
		keywords: 'docs help guide manual how to instructions read learn pages get started offline'
	}
];
