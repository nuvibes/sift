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
	lede: 'Free disk space, and bring old thumbnails and previews up to date.',
	/* Where the duplicate settings filed under this pane are drawn: Organize's Near duplicates card. */
	duplicatesScreen: 'Near duplicates',
	/* Removing extra copies is drawn on Organize's Exact duplicates card. */
	copiesScreen: 'Exact duplicates',
	/** The first group: the acts that delete nothing, apart from Cleanup below. */
	upkeep: { name: 'Database, thumbnails and previews' },
	cleanup: {
		name: 'Cleanup',
		help: 'Free disk space by permanently deleting records and files Sift no longer needs, after you see what each row holds.'
	},
	survey: {
		name: 'Count thumbnails and previews on disk',
		help: 'Find out how much space two of the rows below hold, by reading every thumbnail and preview on disk.',
		action: 'Count now',
		counting: 'Counting',
		never: 'Not counted yet',
		counted: (when: string) => `Counted ${when}`,
		/** Beside a greyed Delete: the figure, and why it cannot be deleted from yet. */
		old: (said: string, when: string) => `${said}, as counted ${when}. Count again to delete.`
	},
	cannotCheck: "Couldn't check for leftover files. Reload the page to try again.",
	nothing: 'Nothing to delete.',
	/* Each in the noun its tidying declares for what it counts (`howMany`), never a word that
	   stands for any of them: a run that deleted thumbnails says thumbnails. */
	deleted: (n: number, noun: string, nouns: string) =>
		`${counted(n)} ${n === 1 ? `${noun} was` : `${nouns} were`} deleted.`,
	deletedFrom: (n: number, noun: string, nouns: string) => `${n === 1 ? noun : nouns} deleted from`,
	none: 'None',
	/** "134 tasks": the count with the noun its tidying declares for what it counts. */
	howMany: (n: number, noun: string, nouns: string) => `${counted(n)} ${n === 1 ? noun : nouns}`,
	toFree: (said: string, bytes: string) => `${said}, ${bytes} to free`,
	delete: 'Delete',
	/** A Delete's accessible name, so a list of them is not a list of the same word. */
	deleteWhat: (what: string) => `Delete ${what.toLocaleLowerCase()}`,
	optimize: {
		name: 'Optimize the database',
		help: 'Free disk space and speed up search and slow screens where possible, without changing anything in your library.',
		more: 'Rebuilding the search index can leave the database a little larger, and Sift reuses that room as it writes.',
		freed: (bytes: string, now: string) => `Freed ${bytes}. The database is now ${now}.`,
		nothingFreed: (now: string) => `Nothing freed. The database is now ${now}.`,
		action: 'Optimize'
	},
	rebuild: {
		name: 'Generate all thumbnails again',
		help: 'Generate every thumbnail again, so files imported before a size change get the new size.',
		more: "Thumbnails are generated once, when a file is imported, and scanning again doesn't change them.",
		action: 'Generate',
		queued: (n: number) => `${counted(n)} queued`,
		title: 'Generate all thumbnails again?',
		consequence: (n: number) =>
			`Sift generates the thumbnails for ${filesSaid(n)} again in the background. Nothing is deleted and nothing in your library changes.`,
		consequenceMore:
			'Generating every thumbnail takes a long time on a large library. You can follow or cancel the task in Activity.'
	},
	restyle: {
		name: 'Generate all hover previews again',
		help: 'Bring every hover preview up to date after a length change, keeping each playing until its replacement is ready.',
		more: 'A change to hover preview length applies only to files imported afterwards, until you generate the previews again.',
		action: 'Generate',
		generating: 'Generating',
		upToDate: 'All up to date',
		title: 'Generate all hover previews again?',
		consequence: (n: number) =>
			`Sift generates the hover preview for ${filesSaid(n)} again in the background. Nothing is deleted, and each preview keeps playing until its replacement is ready.`,
		consequenceMore:
			'Nothing else in your library changes, and you can follow or cancel the task in Activity.'
	},
	cannotCount: "Couldn't count",
	files: (n: number) => filesSaid(n),
	quarantine: {
		name: 'Quarantined files',
		help: "Review the files Sift couldn't import in Organize, and choose how long Sift keeps them.",
		more: 'Once you choose how many days to keep quarantined files, Sift deletes older ones once a day, during quiet hours.',
		searchHelp: "Choose how long files Sift couldn't import are kept before Sift deletes them."
	},
	tidy: {
		title: (what: string) => `Delete ${what}?`,
		/** The count and what it frees, in one sentence; the tidying's own `lost` follows it. */
		consequence: (n: number, noun: string, nouns: string, frees: string | null) =>
			`${counted(n)} ${n === 1 ? noun : nouns} ${n === 1 ? 'is' : 'are'} deleted permanently${frees ? `, freeing ${frees}` : ''}.`,
		/** The same, for the one file it is about by its name. */
		consequenceOfOne: (noun: string, file: string) =>
			`The ${noun} for ${file} is deleted permanently.`,
		confirm: 'Delete permanently',
		/** What the list of files under the count is called, and what it leaves out. */
		files: 'Files in this count',
		inHidden: (n: number) =>
			`${n === 1 ? '1 more is' : `${counted(n)} more are`} in Hidden and not named here.`,
		unlockToList: (n: number) =>
			`Unlock Hidden to see ${n === 1 ? "the file's name" : "the files' names"} here, because Sift can't tell what was in Hidden once its folder is gone.`,
		cannotList: "Couldn't list the files. Close this and press Delete to try again.",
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
		working: 'Deleting in the background. You can follow or cancel the delete in Activity.'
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
		help: 'Delete entries for files a scan found gone from your library folders.',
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
