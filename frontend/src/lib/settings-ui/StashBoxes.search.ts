// SPDX-License-Identifier: AGPL-3.0-or-later
/* The stash-box list's own words, and its search entry built from the same object, so the
 * heading on the pane and the result a search finds cannot say two different things. */
import type { Searchable } from './search';

/** The list of stash-boxes and their keys. */
export const STASH_BOX_KEYS = {
	name: 'Stash-box API keys',
	help: 'Add a stash-box and your API key, so Sift can look up your files.'
};

/** The words the section writes itself: the status line and the page one level in. */
export const COPY = {
	lede: 'Add stash-boxes, which are online databases that identify the People and details in your files.',
	status: {
		off: "Off. Sift doesn't look up your files on any stash-box.",
		allOff: 'On, but all of your stash-boxes are off.',
		noKey: 'On, but none of your stash-boxes have a working key.',
		/** One by its name; more are counted, over the list that shows each. */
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
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: 'Stash-box search',
		section: 'stash-boxes',
		keywords: 'stash-box search look up match scenes'
	}
];
