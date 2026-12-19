// SPDX-License-Identifier: AGPL-3.0-or-later
/* Where the three Recognition features stand, as a search finds them on Identify's page. */
import type { Searchable } from './search';

export const SEARCHABLE: Searchable[] = [
	{
		name: 'Recognition',
		key: 'importing.recognition',
		section: 'importing',
		help: 'See whether face recognition, Smart Search and watermark reading are on, each linked to its own page.',
		keywords:
			'recognize recognition faces face smart search natural language similarity describe watermarks watermark site on off switch identify'
	}
];
