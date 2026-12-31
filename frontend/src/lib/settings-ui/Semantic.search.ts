// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Smart Search pane's own words, and its search entries built from the same objects, so a
 * row on the pane and the result a search finds cannot say two different things. */
import { STILL_CHECKING } from './still-checking';
import type { Searchable } from './search';
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { COUNTING_THE_LIBRARY } from '$lib/jobs/estimating';
import { sayLeft } from '$lib/jobs/family';
import { endSaid, type TaskRecord } from '$lib/jobs/standing';
import type { SemanticStatus, SemanticSwitch } from '$lib/search/semantic.svelte';
import { size } from '$lib/library/facts';
import { NOT_ENOUGH_TO_SAY, sayWindow } from '$lib/shell/when';

/** Deleting every description, so the next run describes every file again. */
export const DELETE_INDEX = {
	name: 'Smart Search index',
	help: 'Delete the Smart Search index. Sift needs to process every file again before you can use Smart Search.'
};

/** The words the pane writes itself: the status line, the page one level in, and what the
 * download and a stopped run say. */
export const COPY = {
	lede: 'Find files using natural language descriptions.',
	status: {
		off: 'Turned off.',
		offKept:
			'Off. Sift keeps the files it already processed, so you can turn Smart Search on again at any time.',
		notReady: "On, but you haven't downloaded the models yet.",
		ready: (device: string) => `Ready. Using ${device}.`,
		checking: STILL_CHECKING,
		counts: (described: number, waiting: number, unread = 0) =>
			`${described.toLocaleString()} ${described === 1 ? 'file' : 'files'} processed, ${waiting.toLocaleString()} remaining${unread > 0 ? `, and ${counted(unread)} more waiting for the Scan task` : ''}.`
	},
	more: {
		label: 'More settings',
		help: 'Choose the device Smart Search uses, or download the models again.',
		action: 'Edit'
	},
	models: {
		heading: 'Models',
		help: 'Download the Smart Search models. You only need to do this once.',
		download: 'Download the models',
		downloading: 'Downloading\u2026',
		bar: 'Downloading the models',
		again: 'Download the models again',
		/** The press beside that row: the row already names what it downloads. */
		againPress: 'Download',
		againHelp: 'Only do this if a file is damaged.',
		size: 'The download is a few hundred megabytes. You can leave this page, and follow or cancel it in Activity. If you cancel it, it continues from where it stopped the next time.',
		couldNotStart:
			"Sift couldn't start the download. Check that the computer running Sift is connected to the internet."
	},
	previous: (count: number) =>
		`${count.toLocaleString()} of your files use the previous model. Smart Search can't find these files until Sift processes them again.`,
	stopped: (left: number) =>
		`${filesSaid(left)} ${left === 1 ? "wasn't" : "weren't"} processed. If you turn Smart Search off, Sift cancels the tasks in the queue. Turning it on again doesn't resume them.`,
	stoppedHow: 'To process the rest, use Run now beside Process files for Smart Search in',
	stoppedWhere: 'Tasks',
	leave: 'Sift processes your files in the background, so you can leave this page.',
	switchOver: {
		label: 'New Smart Search models',
		start: 'Process again',
		now: 'Switch now',
		more: 'More for the new models',
		onHold: 'You canceled the tasks for the new models. Click Process again to continue.',
		nowSays:
			"Smart Search changes to the new models now and deletes the old index. You can't undo this.",
		nowMore: "Smart Search can't find files that the new models haven't processed yet.",
		stop: 'Stop and delete',
		stopHelp:
			'Sift stops processing files with the new models and deletes their index. Smart Search keeps its current models.',
		bar: 'Processing with the new models',
		couldNotStart:
			"Sift couldn't start processing files with the new models. Try again in a moment.",
		couldNotSwitch: "Sift couldn't change to the new models. Try again in a moment.",
		couldNotStop: "Sift couldn't stop processing files with the new models. Try again in a moment."
	},
	forget: {
		help: 'Delete the Smart Search index. Sift will need to process your files again before you can use Smart Search.',
		action: 'Delete index'
	}
} as const;

/** Where Smart Search stands, in one line under its switch, shared with the Recognition switches
 * on Importing. */
export function semanticStatusLine(
	status: SemanticStatus | null,
	enabled: boolean,
	device: string,
	counts?: { done: number; left: number }
): string | null {
	if (status === null) return null;
	if (!status.supported) return status.problem ?? null;
	if (!enabled) return status.indexed_frames > 0 ? COPY.status.offKept : COPY.status.off;
	if (!status.ready) return status.problem ?? COPY.status.notReady;
	const standing = status.device_checking ? COPY.status.checking : COPY.status.ready(device);
	/* No figure yet while the library's kept counts are built: never "0 not described yet". */
	if (counts === undefined && status.counted === false)
		return `${standing} ${COUNTING_THE_LIBRARY}.`;
	return `${standing} ${COPY.status.counts(
		counts?.done ?? status.described_files,
		counts?.left ?? status.waiting_files,
		status.unread_files
	)}`;
}

/** What moving this library to the new models gains and costs, in one paragraph: figures, the
 * download where the files are not here, the space both sets take, and the time on this device
 * where it has a pace to go by. */
export function switchOffer(offer: SemanticSwitch): string {
	const gain =
		`The new models show the picture you're looking for first ${offer.found_first_after}% of the time, ` +
		`compared with ${offer.found_first_now}% for your current models.`;
	const how =
		'Sift processes your files again in the background. Smart Search keeps working with your current models, and changes to the new models when Sift is done. Files you import before then appear in Smart Search after the change.';
	const costs: string[] = [];
	const download = offer.download_bytes > 0 ? size(offer.download_bytes) : null;
	if (download) costs.push(`It downloads ${download} of models`);
	const disk = offer.disk_bytes > 0 ? size(offer.disk_bytes) : null;
	if (disk) costs.push(`takes about ${disk} of extra space until the switch`);
	const time = sayWindow(offer.seconds_low, offer.seconds_high);
	if (time !== NOT_ENOUGH_TO_SAY) costs.push(`takes ${time} on the computer running Sift`);
	const cost = costs.length ? ` ${sentence(costs)}.` : '';
	return `${gain} ${how}${cost}`;
}

/** Several clauses as one sentence, the first capitalized. */
function sentence(clauses: string[]): string {
	const said =
		clauses.length > 1
			? `${clauses.slice(0, -1).join(', ')} and ${clauses[clauses.length - 1]}`
			: clauses[0];
	return `${said.charAt(0).toUpperCase()}${said.slice(1)}`;
}

/** How far a switch-over has got: described, of how many, and the time left, as the task's own
 * record says them, which When to run draws on this pane; the figures alone until that is read. */
export function switchProgress(
	going: SemanticSwitch,
	record: TaskRecord | null = null,
	eco = false
): { fraction: number | null; line: string } {
	// At rest with files waiting, it is still of the run before the press.
	const before = record?.state === 'idle' && going.waiting !== 0;
	const whole = record !== null && record.total > 0 && !before;
	if (!whole && (going.waiting === null || going.waiting === undefined))
		return { fraction: null, line: `${COUNTING_THE_LIBRARY}.` };
	const done = whole ? record.done : going.described;
	const total = whole ? record.total : going.described + (going.waiting ?? 0);
	// Nothing to describe is no progress to draw.
	if (total === 0) return { fraction: null, line: '' };
	const fraction = done / total;
	const time = whole && !going.on_hold && done < total ? endSaid(record.ends, eco) : null;
	const left = time ? ` \u00b7 ${sayLeft(time)}` : '';
	return {
		fraction,
		line: `${done.toLocaleString()} of ${total.toLocaleString()} \u00b7 ${Math.round(fraction * 100)}%${left}`
	};
}

const OR_SWITCH = 'or Switch now to use the new models anyway.';

/** Files tried with the new models and not described: Sift never switches past them by itself.
 * One file is named in front of it. */
export const HELD_BACK_ONE = `couldn't be processed with the new models. It may be on a drive that isn't connected. Click Process again to try again, ${OR_SWITCH}`;

export function switchHeldBack(files: number): string {
	return `${filesSaid(files)} couldn't be processed with the new models. They may be on a drive that isn't connected. Click Process again to try again, ${OR_SWITCH}`;
}

/** Files the new models have never tried, with no task queued for them. */
export function switchUntried(files: number): string {
	const [are, them] = files === 1 ? ["isn't", 'it'] : ["aren't", 'them'];
	return `${filesSaid(files)} ${are} processed with the new models yet, and nothing is in the queue. Click Process again to process ${them}, ${OR_SWITCH}`;
}

/** Where no file it waits for can be shown to this user: no count and no name. */
export const HELD_BACK_UNSEEN = `The new models haven't processed some files yet. Click Process again to process them, ${OR_SWITCH}`;

/** The files the switch leaves behind, by why, or null for none. */
export function switchNotWaitedFor(gone: number, unreadable: number): string | null {
	const said: string[] = [];
	if (gone > 0)
		said.push(
			`${filesSaid(gone)} that ${gone === 1 ? 'is' : 'are'} no longer in your library folders`
		);
	if (unreadable > 0) said.push(`${filesSaid(unreadable)} that it can't read`);
	return said.length > 0 ? `Sift doesn't wait for ${said.join(' or ')}.` : null;
}

/** Whether files wait with no task for them, so Process again is the press to offer. */
export function switchWaits(over: SemanticSwitch): boolean {
	const waits = over.untried > 0 || over.held_back > 0 || over.held_back_unseen;
	return over.on_hold || (over.running_jobs === 0 && waits);
}

export const HELD_BACK_PAGE = {
	title: "Files the new models couldn't process",
	press: 'Show which',
	aFile: 'A file'
} as const;

/** After the switch, while the old descriptions are cleared a little at a time. */
export function switchClearing(files: number): string {
	return `Changed to the new models. Deleting the old index: ${counted(files)} ${files === 1 ? 'file' : 'files'} left.`;
}

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.more.label,
		key: 'semantic.more',
		section: 'semantic',
		help: COPY.more.help,
		keywords: 'smart search models device gpu cpu download again advanced expert'
	},
	/* On the page behind More settings, filed under it: the page claims it, so it opens the page
	   and rings the row. */
	{
		name: COPY.models.again,
		key: 'semantic.models',
		section: 'semantic',
		page: COPY.more.label,
		help: COPY.models.againHelp,
		keywords: 'smart search models download again fresh copy damaged repair'
	},
	{
		...DELETE_INDEX,
		key: 'semantic.forget',
		section: 'semantic',
		keywords: 'reset clear delete index descriptions smart search start over'
	},
	/* Offered only to a library on the older models, and findable whenever it is. */
	{
		name: COPY.switchOver.label,
		key: 'semantic.switch',
		section: 'semantic',
		help: 'Process your library again with newer, more accurate Smart Search models.',
		keywords: 'smart search new models switch upgrade standard compact describe again accuracy'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.models.heading,
		section: 'semantic',
		keywords: 'models smart search download clip'
	}
];
