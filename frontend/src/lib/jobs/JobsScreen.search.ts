// SPDX-License-Identifier: AGPL-3.0-or-later

import { currentShare, turboModeSays } from '$lib/components/shell/turbo-mode';
import { allNamed, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted, filesSaid } from '$lib/entity/entity-counts';

const STARTS: Readonly<Record<string, string>> = {
	work: 'as files are imported',
	quiet: 'during quiet hours'
};

function starting(pressed: number, others: number, when: string | undefined): string | null {
	const starts = when === undefined ? undefined : STARTS[when];
	if (pressed + others === 0) return null;
	const all = pressed + others === 1 ? 'It starts' : 'They start';
	if (others === 0 || when === 'press') return `${all} when you click Run now.`;
	if (!starts) return null;
	if (pressed === 0) return `${all} ${starts}.`;
	const some = `${counted(pressed)} ${pressed === 1 ? 'starts' : 'start'}`;
	return `${some} when you click Run now, ${counted(others)} ${starts}.`;
}

const someRuns = (n: number) => (n === 1 ? 'the 1 run' : `the ${counted(n)} runs`);

export const COPY = {
	tabs: { tasks: 'Tasks', history: 'App History', log: 'Logs' },
	tabsLabel: 'Tasks and what Sift has been doing',
	runNow: 'Run now',
	pause: 'Pause',
	resume: 'Resume',
	resumeImports: 'Resume every paused import',
	resumesImports: 'Resume starts every paused import again.',
	cancel: 'Cancel',
	more: (title: string) => `More for ${title}`,
	all: {
		run: 'Run all',
		pause: 'Pause all',
		resume: 'Resume all',
		cancel: 'Cancel all',
		runs: (n: number) =>
			`Start ${n === 1 ? 'the 1 task that has' : `the ${counted(n)} tasks that have`} work to do.`,
		pauses: (n: number) =>
			n === 0
				? 'Stop tasks from starting until you resume them.'
				: `Pause ${someRuns(n)}, and stop other tasks from starting until you resume.`,
		resumes: (n: number) =>
			n === 0 ? 'Allow paused tasks to start again.' : `Resume ${someRuns(n)} you paused.`,
		cancels: (n: number) => `Cancel ${someRuns(n)}, after you confirm.`,
		ran: (started: number, refused: number, idle: number) =>
			[
				started > 0 ? `Started ${counted(started)} ${started === 1 ? 'task' : 'tasks'}.` : null,
				idle > 0 && started + refused > 0 ? `${counted(idle)} had nothing to do.` : null,
				refused > 0 ? `${counted(refused)} couldn't start.` : null
			]
				.filter(Boolean)
				.join(' ') || 'All tasks are up to date.',
		benchmark: 'The benchmark runs first. It only runs once and takes up to 10 minutes.',
		turnedOff: 'Turned off. Turn the feature on under',
		close: 'Close',
		cannotRun: "Sift couldn't start the tasks",
		cannotPause: "Sift couldn't pause the tasks",
		cannotResume: "Sift couldn't resume the tasks",
		cannotCancel: "Sift couldn't cancel the tasks",
		group: 'All tasks',
		title: (n: number) => (n === 1 ? 'Cancel the run?' : `Cancel all ${counted(n)} runs?`),
		consequence:
			"This also cancels running tasks. It doesn't delete anything, and the next scan processes any files that aren't done yet.",
		confirm: 'Cancel all runs',
		sum: (n: number) => `${counted(n)} ${n === 1 ? 'run' : 'runs'}`,
		steps: (n: number, atLeast = false) =>
			`${counted(n)}${atLeast ? '+' : ''} ${n === 1 && !atLeast ? 'step' : 'steps'}`,
		list: 'The runs this cancels'
	},
	nothingRuns: 'No tasks are running or waiting.',
	pausedAll: 'All tasks are paused until you resume them.',
	cancelPass: (title: string) => `Cancel ${title}?`,
	cancelPassSays:
		"This cancels every run that hasn't finished. Work that's already done stays, and you can run the task again.",
	columns: {
		task: 'Task',
		status: 'Status',
		progress: 'Progress',
		left: 'Time left',
		last: 'Last run',
		when: 'When to run'
	},
	groups: { import: 'Import tasks', other: 'Other tasks' },
	table: 'Tasks',
	chip: {
		scheduled: 'Scheduled',
		settling: 'Waiting for changes',
		putOff: 'Put off',
		pausing: 'Pausing'
	},
	isPaused: 'Paused',
	mixed: 'Mixed',
	does: {
		fingerprint: 'Creates a fingerprint of each new file so Sift can detect duplicates.',
		download: 'Downloads files from Sites.',
		transcode: "Transcodes videos your browser can't play.",
		swap_session: "Sends files to and receives files from another person's Sift.",
		update_users: 'Updates the files and totals each User sees after a large change.'
	},
	about: (title: string) => `About ${title}`,
	details: (title: string) => `the details of ${title}`,
	whenLine: 'When to run',
	lastLine: 'Last run',
	never: 'Never',
	runsQueued: (n: number) => `${counted(n)} runs queued`,
	scanStops: 'The scan pauses after the current file.',
	finishing: 'Finishing the current file before pausing.',
	filesFailed: (n: number) => `${filesSaid(n)} failed`,
	someFailed: (n: number) => `${counted(n)} failed`,
	stepsFailed: (n: number) => `${counted(n)} ${n === 1 ? 'step' : 'steps'} failed`,
	seeEach: 'See each one and why',
	tryAgain: 'Try again',
	models: 'Download the models in',
	tries: (n: number, most: number) => `Try ${n} of ${most}.`,
	unlock: 'Unlock',
	showSteps: 'Show its steps',
	presses: 'Actions',
	cannotPause: (title: string) => `Sift couldn't pause ${title}`,
	cannotResume: (title: string) => `Sift couldn't resume ${title}`,
	cannotCancel: (title: string) => `Sift couldn't cancel ${title}`,
	list: {
		heading: 'Task Queue',
		all: 'All',
		blockedWaits: 'Blocked. These tasks need something first, such as your password',
		failed: (n: number) => (n === 1 ? 'One run failed.' : `${counted(n)} runs failed.`),
		failedOne: (task: string) => `\u201c${task}\u201d`,
		failedOn: ' on ',
		failedEnd: ' failed.',
		showFailed: 'Show the failed runs',
		showMore: 'Show more',
		showLess: 'Show less',
		whyFailed: (press: string, subject: string) => `${press}: why ${subject} failed`,
		type: { label: 'Type', help: 'Filter by task.' },
		everything: 'Everything',
		older: 'Runs from older versions',
		noneOfType: 'No runs of this type.',
		noneOfTypeInState: 'No runs of this type with this status.',
		noneInState: 'No tasks with this status.'
	},
	steppingBack: (state: 'less' | 'full') => `${turboModeSays(state, currentShare())}.`,
	left: (n: number) => `${filesSaid(n)} left`,
	starts: starting,
	takes: (about: string) => `A run takes ${about}.`,
	partsTake: (parts: string, many: boolean, about: string) =>
		`${parts} ${many ? 'take' : 'takes'} ${about}.`,
	startsMore: (n: number) =>
		`${counted(n)} more ${n === 1 ? 'file starts' : 'files start'} when you click Run now.`,
	reading: (read: number, left: number) =>
		left > 0
			? `${filesSaid(read)} processed, ${counted(left)} remaining`
			: `${filesSaid(read)} read`,
	waitsFor: (folders: readonly ToastPiece[]): ToastPiece[] => [
		{ text: 'Waiting to reconnect to ' },
		...allNamed(folders),
		{ text: '.' }
	],
	moreSteps: 'Show more steps',
	failed: 'Failed',
	stateHint: {
		working: 'Sift is working on this task now.',
		due: 'This task starts after the tasks before it finish.',
		later: 'This task starts automatically at the time shown.',
		held: "This task can't run for the reason shown.",
		cannotRun: "This task can't run. The reason is beside this status.",
		done: 'This task is up to date.',
		notRunYet: "This task hasn't run yet.",
		idle: "This task has files left but isn't running. To see what starts it, look beside the count.",
		counting: 'Sift is still counting the files for this task.',
		off: 'This task is off.'
	}
} as const;
