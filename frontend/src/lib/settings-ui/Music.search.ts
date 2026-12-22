// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Music pane's words, and what somebody can type to find what it adds. */
import type { Searchable } from './search';

export const COPY = {
	/* The lookup task's row, drawn while the lookup is on. */
	lookup: {
		name: 'When songs are looked up on AcoustID',
		label: 'When songs are looked up',
		owed: (files: number) =>
			`${files.toLocaleString()} ${files === 1 ? 'file has' : 'files have'} a music fingerprint and no song yet.`,
		/* Files AcoustID was asked about and did not know. Asked again only by Ask again below. */
		notKnown: (files: number) =>
			`AcoustID didn't know the song in ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'}.`,
		/* Its presses are on Tasks, like every task's: this says where. */
		runIn: 'Run the lookup in'
	},
	/* Asking AcoustID again about the files it did not know. */
	again: {
		name: 'Ask AcoustID again',
		label: 'Ask AcoustID again',
		action: 'Ask again',
		help: (files: number, days: number) =>
			files > 0
				? `Ask AcoustID again about the ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'} AcoustID didn't know, once ${days} days have passed since Sift last asked.`
				: `There's no file to ask about again yet, because each one waits ${days} days after Sift last asked.`,
		more: "AcoustID learns new songs over weeks. To ask about one file sooner, use the file's own menu."
	},
	lede: "Find the files that share a song, and let Sift look up the song's name for you.",
	fingerprints: {
		heading: 'Music fingerprints',
		help: "Match files that share a song by a short summary of each file's sound, created without sending anything anywhere.",
		when: {
			name: 'When music fingerprints are generated',
			label: 'When to run',
			help: 'Choose when new files get their music fingerprints, or run it now.'
		}
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.lookup.name,
		key: 'music.acoustid-when',
		section: 'music',
		keywords: 'music song names acoustid lookup look up schedule when run'
	},
	{
		name: COPY.again.name,
		key: 'music.acoustid-again',
		section: 'music',
		keywords: 'music song names acoustid ask again unknown not known retry look up'
	},
	{
		name: COPY.fingerprints.when.name,
		key: 'music.fingerprints',
		section: 'music',
		help: COPY.fingerprints.when.help,
		keywords: 'music song track audio sound fingerprint chromaprint acoustid match schedule when'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.fingerprints.heading,
		section: 'music',
		keywords: 'music fingerprints acoustid identify songs tracks'
	}
];
