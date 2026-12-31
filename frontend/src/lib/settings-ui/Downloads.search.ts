// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Downloads pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose what Sift downloads, where it saves downloads to and how it names them.',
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
		help: 'Set how many files download at the same time, how fast downloads go, and when Sift waits or retries.',
		open: 'Edit'
	},
	cannotLoad: "Sift couldn't load these settings.",
	notSaved: "Sift couldn't save your change"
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
