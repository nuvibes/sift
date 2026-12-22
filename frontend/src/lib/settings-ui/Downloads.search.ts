// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Downloads pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose what Sift downloads from a link, where each file is saved and what each file is called.',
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
		help: 'Set how many downloads run together, how fast each one goes, and when Sift waits or tries again.',
		open: 'Edit'
	},
	cannotLoad: "Couldn't load these settings. The rest of the screen still works.",
	notSaved: "Your change couldn't be saved"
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
