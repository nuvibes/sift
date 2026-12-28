// SPDX-License-Identifier: AGPL-3.0-or-later
/* The words `JobsScreen.svelte` adds to Tasks and Activity; each tab's contents bring their own. */

import { currentShare, turboModeSays } from '$lib/components/shell/turbo-mode';
import { counted, filesSaid } from '$lib/entity/entity-counts';

/* What starts a pass's files by themselves, by its task's When (`quiet_hours.WHENS`). */
const STARTS: Readonly<Record<string, string>> = {
	work: 'as files are imported',
	quiet: 'during quiet hours'
};

/* The files a pass has left with no job for any of them, and what starts them: the ones only a
 * press reaches (`forPress`) apart from the ones an import or quiet hours does. */
function filesLeft(n: number, forPress: number, starts: string | undefined): string {
	const total = `${filesSaid(n)} left`;
	if (forPress >= n) return `${total}: runs when you press Run now`;
	if (!starts) return total;
	if (forPress === 0) return `${total}: runs ${starts}`;
	const pressed = `${counted(forPress)} ${forPress === 1 ? 'runs' : 'run'}`;
	return `${total}: ${pressed} when you press Run now, ${counted(n - forPress)} ${starts}`;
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
		/* The fold the queue waits behind, counting what is in it; it opens a page at a time. */
		fold: (n: number) => (n < 2 ? 'Show the queue' : `Show the queue of ${counted(n)} runs`),
		/* Said over the queue whether it is open or shut: a failure is never folded away. */
		failed: (n: number) => (n === 1 ? 'One run failed.' : `${counted(n)} runs failed.`),
		/* The one failed run by its task, with the file or folder it was on between the two. */
		failedOne: (task: string) => `\u201c${task}\u201d`,
		failedOn: ' on ',
		failedEnd: ' failed.',
		showFailed: 'Show the failed runs',
		type: { label: 'Type', help: 'Show only one type of run.' },
		everything: 'Everything',
		/* Every kind this version no longer runs, as one choice. */
		older: 'Runs from older versions',
		noneOfType: 'No runs of this type.',
		noneOfTypeInState: 'No runs of this type in this state.'
	},
	/* Beside the running count in eco mode or turbo mode: the sidebar leaf's words. */
	steppingBack: (state: 'less' | 'full') => `${turboModeSays(state, currentShare())}.`,
	/* A pass with nothing under way: its files left and what starts them, `forPress` of them only
	   a press of Run now. Never "queued", since no job is. */
	left: (n: number, forPress: number, when: string | undefined): string | null => {
		const starts = when ? STARTS[when] : undefined;
		if (n > 0) return filesLeft(n, when === 'press' ? n : forPress, starts);
		return starts ? `Runs ${starts}` : null;
	},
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
	/* The Hint on a task's state chip: what the state means, by the chip's tone. */
	stateHint: {
		good: 'This task is up to date.',
		accent: 'This task is working through your files now.',
		warn: 'This task is held up. The reason is shown next to this status.',
		held: 'This task is held up for the reason this status gives.',
		plain:
			'This task has files left and nothing is running. What starts them is shown next to the count.',
		off: 'This task is turned off and does nothing until you turn it on.'
	}
} as const;
