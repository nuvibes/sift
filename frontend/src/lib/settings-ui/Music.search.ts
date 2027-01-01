// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const COPY = {
	lookup: {
		name: 'When Songs are looked up on AcoustID',
		label: 'When Songs are looked up',
		owed: (files: number) =>
			`${files.toLocaleString()} ${files === 1 ? 'file has' : 'files have'} a music fingerprint but no Song yet.`,
		notKnown: (files: number) =>
			`AcoustID didn't recognize the Song in ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'}.`,
		runIn: 'Run the lookup in'
	},
	again: {
		name: 'Ask AcoustID again',
		label: 'Ask AcoustID again',
		action: 'Ask again',
		help: (files: number, days: number) =>
			files > 0
				? `Look up the ${files.toLocaleString()} ${files === 1 ? 'file' : 'files'} AcoustID didn't recognize again, ${days} days after the last lookup.`
				: `There aren't any files to look up again yet. Each file waits ${days} days after its last lookup.`,
		more: 'AcoustID adds new Songs over time. To look up one file sooner, use its own menu.'
	},
	lede: 'Use music recognition to match Songs to your files.',
	fingerprints: {
		heading: 'Music fingerprints',
		help: "Create a music fingerprint of each file, which Sift uses to match files with the same Song. This doesn't send anything online.",
		when: {
			name: 'When music fingerprints are generated',
			label: 'When to run',
			help: 'Choose when Sift creates music fingerprints, or run it now.'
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
	{
		name: COPY.fingerprints.heading,
		section: 'music',
		keywords: 'music fingerprints acoustid identify songs tracks'
	}
];
