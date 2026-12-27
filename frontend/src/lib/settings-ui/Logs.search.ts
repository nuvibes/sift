// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Logs tab of Tasks and Activity: its words, and what somebody can type to find it. */
import type { operations } from '$lib/api/schema';
import type { Searchable } from './search';

/* A level the log route filters by, as the server declares it. */
type ServerLevel = NonNullable<
	NonNullable<operations['recent_api_logs_get']['parameters']['query']>['level']
>;

/* The levels a record can carry, quietest first: the server's `LEVELS`, checked against it. */
export const LOG_LEVELS = [
	'debug',
	'info',
	'warning',
	'error',
	'critical'
] as const satisfies readonly ServerLevel[];

export type LogLevel = (typeof LOG_LEVELS)[number];

/* Compiles only while every server level is in the list above. */
const EVERY_LEVEL: Exclude<ServerLevel, LogLevel> extends never ? true : never = true;
void EVERY_LEVEL;

export const COPY = {
	heading: 'Logs',
	help: 'Read the record of what Sift did, so you can find out why something went wrong.',
	/* Over the settings that decide what goes into the log, last on the tab. */
	settings: 'Log settings',
	library: 'Library',
	app: 'This app',
	/* The app's own log on the computer running Sift, read from another computer through the server. */
	appThere: 'Sift app',
	bothCovers:
		"Each line names the log it's from. Library lines record what the library did, such as scans, downloads, tasks and requests. This app lines record what the app on this device did, such as dragging a file out, updating or moving the library.",
	bothThereCovers: (machine: string | null) =>
		`Each line names the log it's from. Library lines record what the library did, such as scans, downloads, tasks and requests. Sift app lines record what the Sift app on ${machine ?? 'the computer running Sift'} did, such as starting Sift, updating it or moving its data.`,
	level: 'Show',
	levelHelp: 'Choose how much of the log to show. Each level also shows everything more serious.',
	/* Python's own level names, one for each of `LOG_LEVELS`. */
	levels: {
		critical: 'Critical',
		error: 'Error',
		warning: 'Warning',
		info: 'Info',
		debug: 'Debug'
	},
	narrow: 'Filter the log',
	refresh: 'Refresh',
	copy: 'Copy for a bug report',
	copied: 'Copied',
	download: 'Download log',
	creating: 'Creating the log file\u2026',
	downloadTrailer: 'Download redacted log',
	fileName: (stamp: string) => `sift-log ${stamp}.zip`,
	savedTo: (folder: string) => `Saved to ${folder}`,
	savedInBrowser: "Saved to your browser's downloads.",
	cannotDownload: "Couldn't download the log. Try again.",
	cannotCreate: (reason: string) => `Couldn't create the log file: ${reason}.`,
	blocked: 'Your browser blocked copying. Select the lines and copy them by hand.',
	cannotLoad: "Couldn't load the log.",
	emptyTitle: 'Nothing written yet',
	empty: 'The log is empty. Lines appear here as Sift works.',
	noMatchTitle: 'Nothing matches',
	noMatch: 'No line in the log matches. Choose Debug or change the words in the box.',
	/* A narrowed read stops looking after the newest part of the log (see `SEARCH_BUDGET` on the
	   server), and says so rather than letting "no errors" stand for "not looked". */
	partly: (searched: string) =>
		`Only the newest ${searched} of the log was searched. Older lines were not.`,
	olderLeftOut: (log: string) =>
		`Older ${log} lines are left out, so both logs cover the same period. Filter the log to see the older lines.`,
	appNarrowed: (app: string) => `The filter searched only the newest 500 lines of the ${app} log.`,
	where: (log: string, size: string, path: string) => `${log}: ${size} at ${path}`
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.heading,
		key: 'activity.log',
		section: 'tasks',
		show: 'log',
		help: COPY.help,
		keywords:
			'logs log file critical error errors warning warnings info debug troubleshoot bug report copy download redacted personal details hide what went wrong crash diagnostics level narrow search'
	},
	{
		name: COPY.settings,
		key: 'activity.log.settings',
		section: 'tasks',
		show: 'log',
		keywords: 'log settings detail detailed size limit hide personal details download log'
	}
];
