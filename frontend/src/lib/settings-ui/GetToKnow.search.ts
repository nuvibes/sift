// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Get to know Sift pane's words, and what somebody can type to find it. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Try what Sift can do, one short path at a time, with each step ticked as you finish it.',
	tours: 'Tours',
	toursHelp: 'Walk a short tour of the controls again, from where it starts.',
	startAgain: 'Start again'
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: 'Learning paths',
		section: 'get-to-know',
		help: COPY.lede,
		keywords:
			'getting started learning paths goals achievements learn tour tips first steps tutorial progress'
	},
	{
		name: COPY.tours,
		section: 'get-to-know',
		key: 'get-to-know.tours',
		help: COPY.toursHelp,
		keywords: 'tour guide walk through start again show me around help'
	}
];
