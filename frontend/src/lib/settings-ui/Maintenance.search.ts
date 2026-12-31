// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Maintenance pane's words, and what somebody can type to find them. */
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { components } from '$lib/api/schema';
import type { Searchable } from './search';

/* How many library folders a Cleanup row names before it folds the rest behind their count. */
const MOST_PLACES = 5;

type Place = components['schemas']['LeftoverPlaceView'];

function runsOf(places: readonly Place[]): ToastPiece[] {
	return places.flatMap((one, at) => [
		{ text: `${at ? ', ' : ''}${counted(one.count)} in ` },
		one.folder_id ? thing('folder', one.folder_id, one.name) : { text: one.name }
	]);
}

export const COPY = {
	lede: 'Free up disk space, and update old thumbnails and previews.',
	/* Where the duplicate settings filed under this pane are drawn: Organize's Near duplicates card. */
	duplicatesScreen: 'Near duplicates',
	/* Removing extra copies is drawn on Organize's Exact duplicates card. */
	copiesScreen: 'Exact duplicates',
	/** The first group: the acts that delete nothing, apart from Cleanup below. */
	upkeep: { name: 'Database, thumbnails and previews' },
	cleanup: {
		name: 'Cleanup',
		help: "Permanently delete records and files Sift doesn't need anymore. You can see what each one includes first."
	},
	survey: {
		name: 'Count thumbnails and previews on disk',
		help: 'Check how much disk space your thumbnails and previews use.',
		action: 'Count now',
		counting: 'Counting',
		never: 'Not counted yet',
		counted: (when: string) => `Counted ${when}`,
		/** Beside a greyed Delete: the figure, and why it cannot be deleted from yet. */
		old: (said: string, when: string) => `${said}, counted ${when}. Count again to delete.`
	},
	cannotCheck: "Sift couldn't check for files to delete. Reload the page to try again.",
	nothing: 'Nothing to delete.',
	/* Each in the noun its tidying declares for what it counts (`howMany`), never a word that
	   stands for any of them: a run that deleted thumbnails says thumbnails. */
	deleted: (n: number, noun: string, nouns: string) =>
		`${counted(n)} ${n === 1 ? `${noun} was` : `${nouns} were`} deleted.`,
	deletedFrom: (n: number, noun: string, nouns: string) => `${n === 1 ? noun : nouns} deleted from`,
	none: 'None',
	/** "134 tasks": the count with the noun its tidying declares for what it counts. */
	howMany: (n: number, noun: string, nouns: string) => `${counted(n)} ${n === 1 ? noun : nouns}`,
	toFree: (said: string, bytes: string) => `${said}, which frees up ${bytes}`,
	delete: 'Delete',
	/** A Delete's accessible name, so a list of them is not a list of the same word. */
	deleteWhat: (what: string) => `Delete ${what.toLocaleLowerCase()}`,
	optimize: {
		name: 'Optimize the database',
		help: "Free up disk space and make searches and pages faster. This doesn't change anything in your library.",
		more: 'Rebuilding the search index can make the database slightly larger. Sift reuses this space later.',
		freed: (bytes: string, now: string) => `Freed up ${bytes}. The database is now ${now}.`,
		nothingFreed: (now: string) => `There wasn't any space to free up. The database is ${now}.`,
		action: 'Optimize'
	},
	rebuild: {
		name: 'Generate all thumbnails again',
		help: 'Create new thumbnails for every file, for example after you change their size.',
		more: "Sift only creates a file's thumbnail once, when you import it. Scanning again doesn't change it.",
		action: 'Generate',
		queued: (n: number) => `${counted(n)} queued`,
		title: 'Generate all thumbnails again?',
		consequence: (n: number) =>
			`Sift creates new thumbnails for ${filesSaid(n)} in the background. This doesn't delete anything or change your library.`,
		consequenceMore:
			'This takes a long time in a large library. You can follow or cancel it in Activity.'
	},
	restyle: {
		name: 'Generate all hover previews again',
		help: 'Create new hover previews with the length you chose. Your current previews keep playing until the new ones are ready.',
		more: 'Changing the length only affects files you import afterwards, until you generate the previews again.',
		action: 'Generate',
		generating: 'Generating',
		upToDate: 'All up to date',
		title: 'Generate all hover previews again?',
		consequence: (n: number) =>
			`Sift creates new hover previews for ${filesSaid(n)} in the background. Your current previews keep playing until the new ones are ready.`,
		consequenceMore: "This doesn't change your library. You can follow or cancel it in Activity."
	},
	cannotCount: "Sift couldn't count",
	files: (n: number) => filesSaid(n),
	quarantine: {
		name: 'Quarantined files',
		help: "Review files Sift couldn't import, and choose how long to keep them.",
		more: 'After you choose a number of days, Sift deletes older quarantined files once a day during quiet hours.',
		searchHelp: "Choose how long to keep files Sift couldn't import."
	},
	tidy: {
		title: (what: string) => `Delete ${what}?`,
		/** The count and what it frees, in one sentence; the tidying's own `lost` follows it. */
		consequence: (n: number, noun: string, nouns: string, frees: string | null) =>
			`This permanently deletes ${counted(n)} ${n === 1 ? noun : nouns}${frees ? `, which frees up ${frees}` : ''}.`,
		/** The same, for the one file it is about by its name. */
		consequenceOfOne: (noun: string, file: string) =>
			`This permanently deletes the ${noun} for ${file}.`,
		confirm: 'Delete permanently',
		/** What the list of files under the count is called, and what it leaves out. */
		files: 'Files in this count',
		inHidden: (n: number) =>
			`${n === 1 ? "1 more is hidden, so its name doesn't" : `${counted(n)} more are hidden, so their names don't`} show here.`,
		unlockToList: (n: number) =>
			`Unlock Hidden to see ${n === 1 ? "the file's name" : "the files' names"} here. Sift can't tell what was hidden after its folder is gone.`,
		cannotList: "Sift couldn't load the files. Close this and click Delete to try again.",
		/** "69,768 in Pictures, 2 in Videos": the library folders these were in, most first, each the
		    way to its files, and past the largest few the rest behind their count. */
		places: (held: readonly Place[]): ToastPiece[] => {
			const named = held.length > MOST_PLACES + 1 ? held.slice(0, MOST_PLACES) : held;
			const rest = held.slice(named.length);
			const said = runsOf(named);
			if (rest.length) {
				const more = rest.reduce((sum, one) => sum + one.count, 0);
				said.push({
					text: `${counted(more)} in ${counted(rest.length)} other folders`,
					lead: ', ',
					rest: [{ text: ', ' }, ...runsOf(rest)]
				});
			}
			return said;
		},
		working: 'Deleting in the background. You can follow or cancel it in Activity.'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.rebuild.name,
		key: 'maintenance.rebuild',
		section: 'maintenance',
		help: COPY.rebuild.help,
		keywords: 'thumbnails previews sprites broken pictures regenerate rebuild cache repair'
	},
	{
		name: COPY.survey.name,
		key: 'maintenance.survey',
		section: 'maintenance',
		help: COPY.survey.help,
		keywords: 'survey count leftover thumbnails previews faces disk cache orphans'
	},
	{
		name: COPY.cleanup.name,
		key: 'maintenance.tidy',
		section: 'maintenance',
		help: COPY.cleanup.help,
		keywords: 'tidy up clean disk space temporary orphans prune vacuum reclaim delete leftovers'
	},
	/* The server names each Cleanup row; this one is what somebody looks for by name. */
	{
		name: 'Files gone from disk',
		key: 'maintenance.tidy',
		section: 'maintenance',
		help: "Delete records of files that a scan couldn't find in your library folders.",
		keywords: "missing deleted files clean gone can't reach this file dead entries remove stale"
	},
	{
		name: COPY.quarantine.name,
		key: 'maintenance.quarantine',
		section: 'maintenance',
		help: COPY.quarantine.searchHelp,
		keywords: 'quarantine quarantined refused files delete prune clean up keep days'
	},
	{
		name: COPY.optimize.name,
		section: 'maintenance',
		help: COPY.optimize.help,
		keywords: 'optimize settle vacuum analyze database faster slow compact'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.upkeep.name,
		section: 'maintenance',
		keywords: 'database previews thumbnails upkeep optimize generate again'
	},
	{
		name: COPY.restyle.name,
		section: 'maintenance',
		keywords: 'hover previews generate again rebuild thumbnails animated'
	}
];
