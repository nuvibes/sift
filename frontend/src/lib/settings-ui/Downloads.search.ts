// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose what Sift downloads, where it saves downloads to and how it names them.',
	downloadsScreen: 'Downloads',
	groups: {
		downloading: 'What gets downloaded',
		limits: 'Limits',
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
