// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a pasted link will do, per Site: the words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	name: 'Supported Sites',
	help: 'See which Sites you can download from, and which ones need cookies.',
	lede: "When you download a file from any of these Sites, Sift automatically files it under its Site and creates one if it doesn't already exist. Links from other Sites may still work.",
	supported: 'Supported',
	supportedSays: 'Tested and working.',
	routing: 'Routing only',
	routingSays: 'Not officially supported, but usually works using a tunnel.',
	single: 'One link at a time',
	singleSays: 'You can download single links, but not a whole profile or channel.',
	requiredSays: 'You need to add cookies to download anything.',
	partialSays: 'You can download public files without cookies, but other files need them.',
	notNeededSays: 'You can download everything without cookies.',
	unreachable: "Sift isn't responding. Check that it's still running.",
	/* What Show N more counts under the table. */
	noun: 'Sites',
	columns: {
		site: 'Site',
		support: 'Support',
		addresses: 'Addresses',
		bulk: 'Bulk downloads',
		cookies: 'Cookies',
		issues: 'Known issues'
	},
	yes: 'Yes',
	nothingRecorded: 'Nothing recorded'
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.name,
		key: 'sites.supported',
		section: 'sites',
		help: COPY.help,
		keywords:
			'which sites work supported extractors yt-dlp gallery-dl routing only bulk whole profile matrix list sites sift knows'
	}
];
