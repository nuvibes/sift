// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Downloads pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	lede: "Choose what Sift downloads from a link, and where each file lands and what it's called.",
	/* The screen a row drawn there is sent on to: the rail's own word for it. */
	downloadsScreen: 'Downloads',
	groups: {
		downloading: 'What gets downloaded',
		limits: 'Limits',
		/* The message and the sound a finish makes: two settings, one moment. */
		finished: 'When a download finishes'
	},
	more: {
		label: 'More settings',
		title: 'More settings',
		help: 'Set downloads at the same time, speed limit, retries and every wait, including after rate limits and stalls.',
		open: 'Edit'
	},
	cannotLoad: "Couldn't load these settings. The rest of the screen still works.",
	notSaved: "Couldn't save that"
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.more.label,
		key: 'downloads.more',
		section: 'downloads',
		help: COPY.more.help,
		keywords:
			'at the same time speed limit bandwidth pace wait between requests timeout connection timeout stopped responding stalled retries rate limit back off advanced expert'
	}
];
