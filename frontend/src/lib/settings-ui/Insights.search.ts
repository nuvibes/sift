// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Insights pane's words, and what somebody can type to find it. */
import type { Searchable } from './search';

/** The recap switches, a period each, in the order the rows are drawn. */
export const RECAP_KEYS = [
	'insights.recap_day',
	'insights.recap_week',
	'insights.recap_month',
	'insights.recap_year'
] as const;

export const COPY = {
	lede: 'Look back on a day, week, month or year in a few cards.',
	recaps: {
		heading: 'Recaps',
		help: 'Choose which recaps Sift creates, and keep the ones you already have when you turn one off.'
	},
	history: {
		label: 'Pause or clear your history',
		help: 'Pause or clear the history that Insights and recaps are counted from.',
		link: 'Privacy and Security'
	},
	pictures: {
		label: 'Folder for saved recap cards',
		help: 'Choose the folder your saved recap cards go to, which is also the folder for your screenshots.',
		link: 'Save screenshots to'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.recaps.heading,
		section: 'insights',
		help: COPY.lede,
		keywords: 'recap recaps daily weekly monthly yearly day week month year cards insights'
	},
	{
		name: COPY.history.label,
		section: 'insights',
		help: COPY.history.help,
		keywords: 'history pause clear insights privacy'
	},
	{
		name: COPY.pictures.label,
		section: 'insights',
		help: COPY.pictures.help,
		keywords: 'save picture recap card screenshot folder'
	}
];
