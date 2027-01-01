// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const STASH_BOX_KEYS = {
	name: 'Stash-box API keys',
	help: 'Add a stash-box and your API key, so Sift can look up your files.'
};

export const COPY = {
	lede: 'Add stash-boxes, which are online databases that identify the People and details in your files.',
	status: {
		off: "Off. Sift doesn't look up your files on any stash-box.",
		allOff: 'On, but all of your stash-boxes are off.',
		noKey: 'On, but none of your stash-boxes have a working key.',
		ready: (names: readonly string[]) =>
			names.length === 1
				? `On. ${names[0]} is turned on.`
				: `On. ${names.length.toLocaleString()} stash-boxes are turned on.`
	},
	more: {
		label: 'More settings',
		help: 'Choose the default stash-box, the maximum difference in length, whether Sift confirms exact matches automatically and what it can create.',
		action: 'Edit'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.more.label,
		key: 'stash-boxes.more',
		section: 'stash-boxes',
		help: COPY.more.help,
		keywords: 'auto-enrich using which stash-box length duration exact matches create new advanced'
	},
	{
		...STASH_BOX_KEYS,
		key: 'stash-boxes.list',
		section: 'stash-boxes',
		keywords: 'stash-boxes stashdb fansdb metadata api key endpoint identify scene lookup match'
	},
	{
		name: 'Stash-box search',
		section: 'stash-boxes',
		keywords: 'stash-box search look up match scenes'
	}
];
