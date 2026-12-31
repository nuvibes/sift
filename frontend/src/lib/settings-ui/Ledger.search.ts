// SPDX-License-Identifier: AGPL-3.0-or-later
/* The whole-install record (the App History tab of Tasks and Activity), its words, and what
 * somebody can type to find it. */
import type { Searchable } from './search';

export const COPY = {
	title: 'App History',
	all: {
		name: 'Library history',
		help: 'See everything you and Sift did in your library.'
	},
	type: { label: 'Type', help: 'Filter by the type of item.' },
	action: { label: 'Action', help: 'Filter by what happened.' },
	/* Everything, or only the decisions: what was decided on Organize and what Sift filed by
	   itself, each with its Undo. */
	show: {
		label: 'Show',
		help: 'Show everything, or only decisions you can undo.',
		everything: 'Everything',
		decisions: 'Decisions'
	},
	cannotLoad: "Sift couldn't load App History. Reload the page to try again.",
	cannotLoadMore: "Sift couldn't load more of App History. Try again.",
	notUndone: "Sift couldn't undo that change",
	emptyTitle: 'Nothing yet',
	empty: 'No history yet',
	noMatchTitle: 'No matches',
	noMatch: 'Change or clear one of the filters above.',
	list: 'Library history, newest first',
	undoing: 'Undoing\u2026',
	undo: 'Undo',
	/* A folded line's Undo: every decision the press it stands for took. */
	undoAll: 'Undo all',
	/* And the question it asks first: a press nobody can see the effect of before pressing would
	   put back thousands of filings on one click. */
	undoAllAsk: (standing: number) =>
		standing === 1 ? 'Undo this decision?' : `Undo ${standing.toLocaleString()} decisions?`,
	undoAllSays: "This undoes each decision separately. Decisions you already undid don't change.",
	/* The words a decision card's own Undo all answers with, so one act reads one way. */
	undoneAll: (undone: number, of: number) =>
		undone === of ? 'All undone' : `${(of - undone).toLocaleString()} already undone`,
	/* A `ran` line's report, opened under it. */
	showReport: 'Show report',
	hideReport: 'Hide report',
	copyReport: 'Copy report',
	copied: 'Copied',
	/* Beside the report and never in it: the text is copied and passed on. */
	hiddenLeftOut: 'Unlock Hidden to include what you hid.',
	cannotReport: "Sift couldn't load that report. Try again.",
	/* A swap's line opens the receipt the swap left, under it. */
	showReceipt: 'Show receipt',
	hideReceipt: 'Hide receipt',
	blocked: 'Your browser blocked copying. Select the report and copy it yourself.',
	/* The two lists that folded into this one, as the narrowings they became. */
	saved: {
		name: 'Saved to a device',
		help: 'See which files someone saved to their own device.'
	},
	decisions: {
		name: 'Decisions',
		help: 'See decisions from Organize and files Sift added automatically, and undo them.'
	},
	runs: {
		name: 'How long tasks take',
		help: 'See how long each task took, how many files it processed and which device it used.'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.title,
		key: 'activity.history',
		section: 'tasks',
		show: 'history',
		help: COPY.all.help,
		keywords:
			'history ledger record log audit provenance what happened who did deleted removed renamed merged shared hidden enriched scanned activity timeline events'
	},
	{
		name: COPY.saved.name,
		key: 'activity.saved',
		section: 'tasks',
		show: 'history',
		help: COPY.saved.help,
		keywords: 'saved downloaded copy kept device export left audit who saved'
	},
	{
		name: COPY.decisions.name,
		key: 'activity.decisions',
		section: 'tasks',
		show: 'history',
		help: COPY.decisions.help,
		keywords:
			'decisions decided recent organize answers answered filed skipped refused undo take back review'
	},
	{
		name: COPY.runs.name,
		key: 'activity.runs',
		section: 'tasks',
		show: 'history',
		help: COPY.runs.help,
		keywords:
			'scan generate identify fingerprint smart search history benchmark speed slow import duration timing runs report copy share compare passes'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.show.label,
		section: 'tasks',
		show: 'history',
		keywords: 'show only decisions everything decided organize filter narrow'
	},
	{
		name: COPY.all.name,
		section: 'tasks',
		show: 'history',
		keywords: 'library history ledger everything that happened record changes'
	}
];
