// SPDX-License-Identifier: AGPL-3.0-or-later
/* Import tasks' words, and what somebody can type to find them. */
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { allNamed, type ToastPiece } from '$lib/components/common/toast-pieces';
import { COPY as PERFORMANCE, MEASURE_ANCHOR } from './Performance.search';
import type { Searchable } from './search';

/* The files a scan has still to read: queued only while a task of the scan's is. */
function unread(n: number, queued: boolean): string {
	return `${filesSaid(n)} ${queued ? 'queued' : 'left to read'}`;
}

export const COPY = {
	/* The benchmark not run yet, and the row it runs from, drawn as a settings link after the
	   sentence. */
	notMeasured: {
		said: "Sift hasn't benchmarked the computer running it yet, which takes up to 10 minutes and finds the fastest way to process your files. Adding your first folder runs the benchmark, or run it from",
		link: `Settings > Performance > ${PERFORMANCE.measure.row}`,
		section: 'performance',
		setting: MEASURE_ANCHOR
	},
	/* While that benchmark waits or runs, in Performance's own words. */
	measuring: PERFORMANCE.measure.busy,
	edit: 'Edit',
	/** An Edit button's accessible name: which stage it opens, so the two are not both "Edit". */
	editStage: (stage: string) => `Edit ${stage}`,
	scan: {
		heading: 'Scan',
		pageTitle: 'Scan settings',
		nothingWaiting: 'Up to date',
		waiting: unread,
		/** The same, where a scan can't read some library folders: no file in them was looked at. */
		outOfReach: (n: number, folders: readonly ToastPiece[], queued: boolean): ToastPiece[] =>
			n === 0
				? [
						{ text: 'Up to date, except ' },
						...allNamed(folders),
						{ text: ", which Sift can't reach." }
					]
				: [{ text: `${unread(n, queued)}. Sift can't reach ` }, ...allNamed(folders), { text: '.' }]
	},
	/** The head of a line of files a product gave up on: "24 files failed", the press that lists
	 * them, each with why. */
	leftOut: (n: number) => `${filesSaid(n)} failed`,
	generate: {
		heading: 'Generate',
		pageTitle: 'Generate settings',
		cannot: (what: string, _files: number) => `Sift couldn't generate ${what}.`
	},
	identify: {
		heading: 'Identify',
		pageTitle: 'Identify settings',
		/* Faces and watermarks are looked for; a file is described for Smart Search. */
		cannot: (what: string, files: number) =>
			what === 'Smart Search'
				? `Sift couldn't describe ${files === 1 ? 'it' : 'them'} for Smart Search.`
				: `Sift couldn't check for ${what}.`
	},
	/* The page a failed count opens: each file, and why. */
	leftOutPage: (what: string) => `Failed: ${what}`,
	leftOutDoor: 'Failed',
	leftOutAll: (n: number) => `Show all ${counted(n)} in Browse`,
	leftOutCannotLoad: "Couldn't load the files that failed.",
	aFile: 'A file',
	noReason: 'Failed with no reason recorded.',
	tryAgain: 'Try again',
	tryingAgain: 'Trying again\u2026',
	nothingMissing: 'Up to date',
	about: (parts: string, about: string) => `${parts}, ${about}`,
	/* A count whose pass cannot say a range: its row's sentence, such as "Calculating: 1:05". */
	untimed: (parts: string, said: string) => `${parts}. ${said}`,
	/* After it, the files the scan has still to bring: when the last of those is done, where that
	   is a time ("about 20 to 40 minutes") and not a sentence of its own. */
	alsoComing: (said: string, until: string | null) => {
		const more = 'More files are still being scanned';
		const begin = said.endsWith('.') ? said : `${said}.`;
		return until && /^[a-z]/.test(until)
			? `${begin} ${more}: ${until} until the last one is done.`
			: `${begin} ${more}.`;
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.scan.heading,
		key: 'tasks.scan.when',
		section: 'tasks',
		keywords:
			'scan rescan refresh reindex find new changed removed files size length type missing import again folders'
	},
	{
		name: COPY.generate.heading,
		key: 'tasks.generate.when',
		section: 'tasks',
		keywords: 'generate thumbnails previews sprites scrubber fingerprints missing build make'
	},
	{
		name: COPY.identify.heading,
		key: 'tasks.identify.when',
		section: 'tasks',
		keywords: 'identify faces recognize describe smart search watermarks look inside'
	},
	{
		name: COPY.scan.pageTitle,
		key: 'importing.scan-settings',
		section: 'tasks',
		keywords: 'scan settings edit'
	},
	{
		name: COPY.generate.pageTitle,
		key: 'importing.generate-settings',
		section: 'tasks',
		keywords: 'generate settings edit'
	},
	{
		name: COPY.identify.pageTitle,
		key: 'importing.identify-settings',
		section: 'tasks',
		keywords: 'identify settings edit'
	}
];
