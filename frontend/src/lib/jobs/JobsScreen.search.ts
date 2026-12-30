// SPDX-License-Identifier: AGPL-3.0-or-later
/* The words `JobsScreen.svelte` adds to Tasks and Activity; each tab's contents bring their own. */

import { currentShare, turboModeSays } from '$lib/components/shell/turbo-mode';
import { counted, filesSaid } from '$lib/entity/entity-counts';

/* What starts a pass's files by themselves, by its task's When (`quiet_hours.WHENS`). */
const STARTS: Readonly<Record<string, string>> = {
	work: 'as files are imported',
	quiet: 'during quiet hours'
};

/* What starts the files a task has left with nothing queued for them: the ones only a press
 * reaches apart from the ones an import or quiet hours does. */
function starting(pressed: number, others: number, when: string | undefined): string | null {
	const starts = when === undefined ? undefined : STARTS[when];
	if (pressed + others === 0) return null;
	const all = pressed + others === 1 ? 'It starts' : 'They start';
	if (others === 0 || when === 'press') return `${all} when you press Run now.`;
	if (!starts) return null;
	if (pressed === 0) return `${all} ${starts}.`;
	const some = `${counted(pressed)} ${pressed === 1 ? 'starts' : 'start'}`;
	return `${some} when you press Run now, ${counted(others)} ${starts}.`;
}

export const COPY = {
	tabs: { tasks: 'Tasks', history: 'App History', log: 'Logs' },
	tabsLabel: 'Tasks and what Sift has been doing',
	/* A bar's press, its pause, resume and cancel; and the whole queue's, on Options. */
	runNow: 'Run now',
	pause: 'Pause',
	resume: 'Resume',
	cancel: 'Cancel',
	pauseAll: 'Pause all tasks',
	resumeAll: 'Resume all tasks',
	pausedAll: 'All tasks are paused: none starts until you resume them.',
	cancelPass: (title: string) => `Cancel ${title}?`,
	cancelPassSays:
		"Every run that hasn't finished is canceled. Work already done is kept, and you can run the task again afterwards.",
	/* The heads of the Activity tab's columns, over Library tasks and the queue. */
	columns: {
		task: 'Task',
		progress: 'Progress',
		left: 'Time left',
		status: 'Status',
		/* Over Other tasks, where Progress says how the last run went. */
		last: 'Last run'
	},
	/* The group headings inside the one list, as the Tasks tab names its own groups. */
	groups: { passes: 'Library tasks', housekeeping: 'Other tasks' },
	/* The one list's name, for a screen reader. */
	summaryLabel: 'Library tasks and other tasks',
	/* The list under the two groups: its heading, and its narrowing by kind (History's Type). */
	list: {
		heading: 'Task Queue',
		/* The fold the queue waits behind, counting what is in it: the line above it counts only the runs
		   still to finish, so the ones that ended are said. */
		fold: (n: number, ended: number) => {
			if (n < 2) return 'Show the queue';
			const some = ended > 0 && ended < n;
			const those = some ? `, including ${ended === 1 ? 'one' : counted(ended)} that ended` : '';
			return `Show the queue of ${counted(n)} runs${those}`;
		},
		/* Said over the queue whether it is open or shut: a failure is never folded away. */
		failed: (n: number) => (n === 1 ? 'One run failed.' : `${counted(n)} runs failed.`),
		/* The one failed run by its task, with the file or folder it was on between the two. */
		failedOne: (task: string) => `\u201c${task}\u201d`,
		failedOn: ' on ',
		failedEnd: ' failed.',
		showFailed: 'Show the failed runs',
		/* A failed run's reason past its two lines, and the press's name for a screen reader. */
		showMore: 'Show more',
		showLess: 'Show less',
		whyFailed: (press: string, subject: string) => `${press}: why ${subject} failed`,
		type: { label: 'Type', help: 'Show only one type of run.' },
		everything: 'Everything',
		/* Every kind this version no longer runs, as one choice. */
		older: 'Runs from older versions',
		noneOfType: 'No runs of this type.',
		noneOfTypeInState: 'No runs of this type in this state.'
	},
	/* Beside the running count in eco mode or turbo mode: the sidebar leaf's words. */
	steppingBack: (state: 'less' | 'full') => `${turboModeSays(state, currentShare())}.`,
	/* A task with nothing under way: its files left, never "queued", since no job is; and, on a line
	   of its own, what starts them. */
	left: (n: number) => `${filesSaid(n)} left`,
	starts: starting,
	/* After it, what a run of them would take. */
	takes: (about: string) => `A run takes ${about}.`,
	/* Beside work under way, the files it does not reach. */
	startsMore: (n: number) =>
		`${counted(n)} more ${n === 1 ? 'file starts' : 'files start'} when you press Run now.`,
	/* A scan while a folder is still being counted. */
	reading: (read: number, left: number) =>
		left > 0
			? `${filesSaid(read)} read, ${counted(left)} still to read`
			: `${filesSaid(read)} read`,
	/* The folders a pass waits for, on a page the press on its state opens. */
	waitingFolders: "Library folders that don't answer",
	waitingFoldersDoor: 'Folders',
	/* The files a pass's products gave up on, on the Failed chip beside its state. */
	failedFiles: (n: number) => `${filesSaid(n)} failed`,
	failedFilesWhy: (n: number) =>
		`Sift couldn't finish ${n === 1 ? 'this file' : 'these files'} for this task. Press to see each one and why.`,
	/* More of a family's steps than the first page held. */
	moreSteps: 'Show more steps',
	/* Why a task failed, on the hover of what says so. */
	failedWhy: (why: string) =>
		`${why.replace(/\.$/, '')}. Press to see this run among the failed runs.`,
	/* The Hint's heading on a failed run. */
	failed: 'Failed',
	/* The Hint on a task's name, where the name alone does not say what it does. */
	taskHint: {
		identify:
			'Finds faces, describes files for Smart Search and reads Site watermarks, so you can search by person, content or Site. Only the parts you turned on run.'
	},
	/* The Hint on a task's state chip: what the state means. */
	stateHint: {
		working: 'This task is working through your files now.',
		due: 'This task is queued and starts when the tasks ahead of it leave room.',
		later: 'This task starts by itself when this status says.',
		held: 'This task is held up for the reason this status gives.',
		cannotRun: 'This task is held up. The reason is shown next to this status.',
		done: 'This task is up to date.',
		notRunYet: "This task hasn't run yet.",
		idle: 'This task has files left and nothing is running. What starts them is shown next to the count.',
		counting: 'Sift is still counting what this task has left.',
		off: 'This task is turned off and does nothing until you turn it on.'
	}
} as const;
