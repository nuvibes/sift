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
	help: 'See a detailed record of what Sift did, to help you find out what went wrong.',
	/* Over the settings that decide what goes into the log, last on the tab. */
	settings: 'Log settings',
	library: 'Library',
	app: 'This app',
	/* The app's own log on the computer running Sift, read from another computer through the server. */
	appThere: 'Sift app',
	bothCovers:
		'Library lines are about scans, downloads, tasks and requests. This app lines are about the Sift app on this device, such as saving files or updating.',
	bothThereCovers: (machine: string | null) =>
		`Library lines are about scans, downloads, tasks and requests. Sift app lines are about the Sift app on ${machine ?? 'the computer running Sift'}, such as starting, updating or moving its data.`,
	level: 'Show',
	levelHelp: 'Choose how much of the log to show. Each level also includes more serious ones.',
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
	savedInBrowser: 'Saved to your downloads folder.',
	cannotDownload: "Sift couldn't download the log. Try again.",
	cannotCreate: (reason: string) => `Sift couldn't create the log file: ${reason}.`,
	blocked: 'Your browser blocked copying. Select the lines and copy them yourself.',
	cannotLoad: "Sift couldn't load the log.",
	emptyTitle: 'Nothing written yet',
	empty: 'The log is empty.',
	noMatchTitle: 'Nothing matches',
	noMatch: 'No matching lines. Choose Debug or change your search.',
	/* A narrowed read stops looking after the newest part of the log (see `SEARCH_BUDGET` on the
	   server), and says so rather than letting "no errors" stand for "not looked". */
	partly: (searched: string) => `Sift only searched the most recent ${searched} of the log.`,
	olderLeftOut: (log: string) =>
		`This only shows ${log} lines from the same period in both logs. Filter the log to see older ones.`,
	appNarrowed: (app: string) => `Sift only searched the most recent 500 lines of the ${app} log.`,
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
