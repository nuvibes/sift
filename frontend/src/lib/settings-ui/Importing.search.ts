// SPDX-License-Identifier: AGPL-3.0-or-later
/* Import tasks' words, and what somebody can type to find them. */
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { allNamed, type ToastPiece } from '$lib/components/common/toast-pieces';
import { COPY as PERFORMANCE, MEASURE_ANCHOR } from './Performance.search';
import type { Searchable } from './search';

export const COPY = {
	/* The benchmark not run yet, and the row it runs from, drawn as a settings link after the
	   sentence. */
	notMeasured: {
		said: "Sift hasn't benchmarked the computer running it yet. The benchmark finds the fastest way to process your files, and takes up to 10 minutes. It runs when you add your first folder, or you can start it in",
		link: `Settings > Performance > ${PERFORMANCE.measure.row}`,
		section: 'performance',
		setting: MEASURE_ANCHOR
	},
	/* While that benchmark waits or runs, in Performance's own words. */
	measuring: PERFORMANCE.measure.busy,
	edit: 'Edit',
	scan: {
		heading: 'Scan',
		pageTitle: 'Scan settings',
		/** The library folders a scan can't read: no file in them was looked at. */
		outOfReach: (folders: readonly ToastPiece[]): ToastPiece[] => [
			{ text: "Sift can't connect to " },
			...allNamed(folders),
			{ text: '.' }
		]
	},
	generate: {
		heading: 'Generate',
		pageTitle: 'Generate settings'
	},
	identify: {
		heading: 'Identify',
		pageTitle: 'Identify settings'
	},
	/* The page a failed count opens: each file, and why. */
	leftOutPage: (what: string) => `Failed: ${what}`,
	leftOutDoor: 'Failed',
	leftOutAll: (n: number) => `Show all ${counted(n)} in Browse`,
	leftOutCannotLoad: "Sift couldn't load the files that failed.",
	aFile: 'A file',
	noReason: 'Failed with no reason recorded.'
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
		page: COPY.scan.pageTitle,
		keywords: 'scan settings edit'
	},
	{
		name: COPY.generate.pageTitle,
		key: 'importing.generate-settings',
		section: 'tasks',
		page: COPY.generate.pageTitle,
		keywords: 'generate settings edit'
	},
	{
		name: COPY.identify.pageTitle,
		key: 'importing.identify-settings',
		section: 'tasks',
		page: COPY.identify.pageTitle,
		keywords: 'identify settings edit'
	}
];
