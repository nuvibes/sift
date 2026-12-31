// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Tasks pane's words, and what somebody can type to find them. */
import { counted } from '$lib/entity/entity-counts';
import type { components } from '$lib/api/schema';
import type { Searchable } from './search';
import { COPY as TABLE } from '$lib/jobs/JobsScreen.search';

export const COPY = {
	lede: 'Choose when each task runs, and see what Sift is doing.',
	cannotLoad: "Couldn't load the tasks. Reload the page to try again.",
	quiet: {
		heading: 'Quiet hours',
		help: 'Choose the hours when nobody uses the computer running Sift, so tasks can run then without slowing anyone down.',
		more: 'Every task set to run during quiet hours waits for them to begin and pauses when they end.',
		range: (from: string, until: string) => `${from} to ${until}`,
		edit: 'Edit quiet hours',
		editShort: 'Edit',
		openNow: (until: string) => `Quiet hours are on now, until ${until}.`,
		allDay: 'Quiet hours are on all day, because they start and end at the same time.',
		awakeNow: 'The computer running Sift is being kept awake for quiet-hours tasks.'
	},
	other: {
		name: 'Other settings',
		help: "Change the task settings that don't belong to any task above."
	},
	/* The row, wherever it is drawn. */
	when: {
		choose: (title: string) => `When to run: ${title}`,
		atQuiet: 'Run during quiet hours',
		/* A row's menu: when it runs, the rarer ways to run it, and part of it. */
		/** Each answer explained, by the server's value for it. */
		notes: {
			work: "Starts by itself as soon as there's work, or at its scheduled time",
			quiet: 'Waits for quiet hours to begin, and pauses when they end',
			press: 'Never starts by itself'
		},
		settings: 'Settings',
		whenHeading: 'When to run',
		parts: 'Parts to run',
		folders: 'Folders to include',
		/* The box over the parts and folders, the one every Add to list has. */
		narrow: (title: string) => `Filter the parts of ${title}`,
		nothingMatches: 'Nothing matches.',
		runTicked: "Run what's ticked now",
		dryRun: 'Dry run',
		dryRunNote: 'See what the task would do, without changing anything',
		dryRunTicked: "Dry run of what's ticked",
		dryStarted:
			'Dry run started. Nothing is changed, and the report appears on this row when the dry run finishes.',
		lastDry: (when: string) => `Dry run ${when}`,
		/* A dry run going now, on the In progress chip: the chip's word, saying which run. */
		dryRunning: 'Dry run in progress',
		dryReport: 'What the dry run found',
		lastDryFailed: (when: string) => `Dry run failed ${when}`,
		mixed: 'Mixed',
		off: 'Turned off.',
		turnOn: 'Turn the feature on under',
		/* A task whose schedule is another pane's: the row says where, before the link. */
		setOn: 'You set when this task runs on',
		/* With how long it took where that is known, as Activity's Other tasks say it. */
		last: {
			done: (when, took) => (took ? `Last finished ${when}, ${took}` : `Last finished ${when}`),
			partly: (when) => `Last finished ${when}, with some work left`,
			nothing_to_do: (when) => `Last ran ${when}, with nothing to do`,
			no_longer_applies: (when) => `Last run no longer needed ${when}`,
			failed: (when) => `Last run failed ${when}`,
			canceled: (when) => `Last run canceled ${when}`
		} satisfies Record<
			components['schemas']['Outcome'],
			(when: string, took: string | null) => string
		>,
		next: (when: string) => `Next ${when}`,
		/* The count says what it counts: "3 runs queued". */
		waiting: (n: number, unit: string) => `${counted(n)} ${unit} queued`,
		said: (exact: string, said: string) => `${exact}. ${said}`,
		/* The lead of a sentence that ends in Activity, as a link: what was started, and the benchmark
		   where the computer running Sift was never measured. */
		started: (named: string | null, benchmarkFirst: boolean) =>
			`Started${named ? ` for ${named}` : ''}. ${
				benchmarkFirst ? 'The benchmark runs first, once, and takes up to 10 minutes. ' : ''
			}Follow the task in`,
		/* The same press on Activity itself: the row, and the parts ticked in its menu. */
		startedRow: (row: string, parts: string | null, benchmarkFirst: boolean) =>
			`You started ${row}${parts ? ` for ${parts}` : ''}. ${
				benchmarkFirst
					? 'The benchmark runs first, once, and takes up to 10 minutes.'
					: 'Its row shows the progress.'
			}`,
		pausedRow: (row: string) => `${row} is queued but paused. Resume it to start it.`,
		/* A press on work somebody paused queues it, and it waits for their Resume: the lead of a
		   sentence that ends in Activity, where Resume is. */
		paused: 'Queued, but the task is paused. To start it, resume the task in',
		/* The upkeep Activity does not list (the backup): its run is read on its own row. */
		startedHere: 'Started. The result shows on this row when the task ends.',
		nothingToDo: 'This task is up to date.',
		startsAt: (at: string) => `Queued. This task runs during quiet hours, which begin at ${at}.`,
		startsNow: 'Queued. This task runs during quiet hours, which are on now.',
		cannotLoad: "Couldn't load this task.",
		cannotRun: "Couldn't start the task. Check that Sift is still running."
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.quiet.heading,
		key: 'tasks.quiet-hours',
		section: 'tasks',
		keywords: 'quiet hours night pause tasks schedule'
	},
	{
		name: TABLE.groups.import,
		key: 'tasks.stages',
		section: 'tasks',
		keywords: 'import tasks scan generate fingerprint identify stages activity progress'
	},
	{
		name: TABLE.groups.other,
		key: 'tasks.others',
		section: 'tasks',
		keywords: 'other tasks duplicates suggestions backup music downloads swaps when to run'
	},
	{
		name: TABLE.all.run,
		key: 'tasks.activity',
		section: 'tasks',
		keywords: 'run all pause all resume all cancel all tasks activity stop start everything'
	},
	{
		name: TABLE.list.heading,
		key: 'tasks.queue',
		section: 'tasks',
		keywords: 'task queue list failed canceled done retry try again clear jobs rows'
	},
	{
		name: COPY.other.name,
		section: 'tasks',
		keywords: 'other settings tasks more'
	}
];
