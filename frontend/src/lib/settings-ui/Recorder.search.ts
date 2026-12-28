// SPDX-License-Identifier: AGPL-3.0-or-later
/* The recorder under the log on the Logs tab: its words, and what somebody can type to find it. */
import { counted } from '$lib/entity/entity-counts';
import type { Searchable } from './search';

const ran = (runs: number) => `${counted(runs)} ${runs === 1 ? 'run' : 'runs'}`;

export const COPY = {
	heading: 'Record something slow',
	help: 'Press Start, do the slow thing anywhere in Sift, then press Stop to see what held it up.',
	otherDevice: "If it was slow on another device, start the recording in that device's browser.",
	startLabel: 'Start a recording',
	start: 'Start',
	stop: 'Stop',
	recording: 'Recording',
	/* The mark in the top bar while a recording runs, read as "Recording — Stop". */
	markLabel: 'Stop the recording',
	endsByItself: 'The recording ends by itself after 5 minutes.',
	elsewhere:
		'Another browser started this recording, so stopping here saves what Sift recorded but nothing from that browser.',
	cannotLoad: "Couldn't load the recorder.",
	cannotStart: "Couldn't start or stop the recording. Try again.",
	verdict: 'What was slow',
	explained: (percent: number) => `What was recorded explains ${percent}% of the wait.`,
	share: (percent: number) => `${percent}% of the wait`,
	sameTime: 'At the same time',
	open: {
		tasks: 'Open the task settings',
		performance: 'Open the performance settings',
		library: 'Open the folder settings',
		playback: 'Open the playback settings',
		verdict: 'Show'
	} as Record<string, string>,
	requests: 'Requests, slowest first',
	statements: 'Database statements, slowest first',
	columns: {
		route: 'Request',
		total: 'Total',
		network: 'Network',
		server: 'Sift',
		databaseWait: 'Database wait',
		database: 'Database'
	},
	runs: (runs: number, over: number) =>
		over > 0 ? `${ran(runs)}, ${counted(over)} slower than Sift allows` : ran(runs),
	load: 'CPU while recording',
	loadHelp: 'Each bar is a few seconds of the recording.',
	sift: 'Sift',
	others: 'Other programs',
	system: 'The system',
	kept: 'Earlier recordings',
	/** One earlier recording's Show, named for a screen reader by when it was taken. */
	showOne: (when: string) => `Show the recording of ${when}`,
	save: 'Save as a file',
	fileName: 'sift-recording.json',
	saved: "Saved to your browser's downloads.",
	cannotSave: "Couldn't save the recording. Try again."
} as const;

/** Where the verdict is drawn: what Stop in the top bar opens. */
export const VERDICT_KEY = 'activity.recorder.verdict';

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.heading,
		key: 'activity.recorder',
		section: 'tasks',
		show: 'log',
		help: COPY.help,
		keywords:
			'slow slowness lag laggy stutter stall stalls buffering freeze hang diagnose diagnosis diagnostics record recording why performance network verdict earlier recordings save file'
	}
];
