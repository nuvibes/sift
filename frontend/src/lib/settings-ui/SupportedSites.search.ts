// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a pasted link will do, per Site: the words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	name: 'Supported Sites',
	help: 'See which Sites Sift can download from, and which of those Sites need cookies.',
	lede: 'Paste a link from any of these Sites, and Sift adds the file to its Site, and to the username when the link names one. Links from other Sites may still download.',
	supported: 'Supported',
	supportedSays: 'Tested and working.',
	routing: 'Routing only',
	routingSays:
		'Not officially supported, but usually works. Requests go through a tunnel you added, to get past regional blocks.',
	single: 'One link at a time',
	singleSays: 'Partly supported. A single link works, but not a whole profile or channel.',
	requiredSays: 'Nothing downloads until cookies are added.',
	partialSays: 'Public files download without cookies, and other files need cookies.',
	notNeededSays: 'Everything downloads without cookies.',
	unreachable: "Couldn't reach Sift. Check that it's still running.",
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
