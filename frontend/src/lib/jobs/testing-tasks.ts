// SPDX-License-Identifier: AGPL-3.0-or-later
/* The list of tasks for a test, and the page of the queue they are read beside. */
import type { components } from '$lib/api/schema';
import type { JobsPage } from './family';
import { choreOf, pageOf, passOf, record } from './testing-records';
import type { TasksView, TaskView } from './tasks.svelte';

type Schemas = components['schemas'];

export const NOW = 1_700_000_000;

const WHENS = [
	{ value: 'work', label: 'As files are imported' },
	{ value: 'quiet', label: 'During quiet hours' },
	{ value: 'press', label: 'Only on a press' }
];

export function taskOf(id: string, title: string, over: Partial<TaskView> = {}): TaskView {
	return {
		...{ id, title, explain: `all about ${title}`, when_help: '', press: 'Run now', reads: [] },
		...{ when: 'work', when_key: `tasks.${id}.when`, whens: WHENS, on: true, cadence: '' },
		...{ setting_keys: [], drawn_keys: [], set_in: '', last: null, next_run: null, rows: [] },
		...{ record: null, types: [id], unit: 'file', units: 'files', off: null, parts: [] },
		...{ locations: false, dry: false, dry_run: null, dry_running: false },
		...over
	};
}

export function tasksOf(tasks: TaskView[], over: Partial<TasksView> = {}): TasksView {
	return {
		quiet_hours: {
			starts: '23:00',
			ends: '07:00',
			open: false,
			opens_at: NOW + 3600,
			closes_at: null
		},
		keep_awake: false,
		awake_now: false,
		folders: [],
		tasks,
		...over
	};
}

/** The tasks a person sees, each with the rows of the page it is. */
export const TASKS: TaskView[] = [
	taskOf('scan', 'Scan', { rows: [{ key: 'scan', parts: [] }] }),
	taskOf('generate', 'Generate', {
		rows: [
			{ key: 'generate', parts: [] },
			{ key: 'fingerprint', parts: ['fingerprint_file'] }
		]
	}),
	taskOf('identify', 'Identify', {
		reads: ['faces', 'smart-search'],
		rows: [
			{ key: 'identify', parts: [] },
			{ key: 'semantic', parts: [] }
		]
	}),
	taskOf('faces', 'Identify faces', { rows: [{ key: 'identify', parts: ['face_scan'] }] }),
	taskOf('smart-search', 'Describe files for Smart Search', {
		rows: [{ key: 'semantic', parts: [] }]
	}),
	taskOf('music', 'Generate music fingerprints', {
		when: 'press',
		rows: [{ key: 'fingerprint', parts: ['audio_fingerprint'] }]
	}),
	taskOf('music-lookup', 'Name songs with AcoustID', {
		...{ when: 'press', record: record({ state: 'off' }), types: ['walk', 'look_up'] },
		off: { key: 'music.lookup', section: 'Music' }
	}),
	taskOf('duplicates', 'Find duplicate files', {
		...{ rows: [{ key: 'dedup_scan', parts: [] }], types: ['dedup_scan'] }
	}),
	taskOf('backup', 'Automatic backup', {
		...{ when: 'press', rows: [{ key: 'backup_run', parts: [] }], types: ['backup_run'] }
	})
];

const part = (
	type: string,
	product: string,
	caption: string,
	done: number,
	total: number,
	over = {}
) => ({
	...{ type, product, caption, done, total, on: true, paused: false },
	...over
});

export const FAMILIES: Record<string, Schemas['PassView']> = {
	scan: passOf('Scan', record({ state: 'working', running: 1, done: 40, total: 50 })),
	generate: passOf(
		'Generate',
		record({ state: 'working', running: 2, left: { queued: 10 }, done: 40, total: 50 }),
		{
			parts: [
				part('thumbnail', 'thumbnails', 'files with a thumbnail', 45, 50),
				part('preview', 'previews', 'files with a hover preview', 5, 10)
			]
		}
	),
	fingerprint: passOf(
		'Fingerprint',
		record({ state: 'working', running: 1, left: { queued: 5 }, done: 45, total: 50 }),
		{
			parts: [
				part('fingerprint_file', 'fingerprints', 'files fingerprinted', 45, 50),
				part('audio_fingerprint', 'music', 'files read for music', 0, 12, { on: false })
			],
			runs: [{ task: 'generate', parts: ['fingerprints'] }]
		}
	),
	identify: passOf('Identify', record({ state: 'idle', done: 50, total: 50 }), {
		parts: [part('face_scan', 'faces', 'files looked at for faces', 50, 50)]
	}),
	semantic: passOf(
		'Describe files for Smart Search',
		record({
			state: 'cannot_run',
			problem: 'Download the models first.',
			done: 0,
			total: 50,
			left: { on_request: 50 }
		})
	)
};

export const CHORES = [
	choreOf('dedup_scan', 'Find duplicate files', record(), 'duplicates'),
	choreOf('backup_run', 'Automatic backup', record(), 'backup'),
	choreOf('download', 'Downloads', record({ state: 'working', running: 1, left: { queued: 3 } }))
];

/** A whole answer to a read of the queue, with these runs on it. */
export function queuePage(over: Partial<JobsPage> = {}): JobsPage {
	return {
		...pageOf(FAMILIES, CHORES),
		...{ total: 0, counts: {}, tallies: { all: 0 }, by_type: {}, names: {}, older: [], work: {} },
		...{ failed_task: null, runs: { unfinished: 0, paused: 0, to_pause: 0 }, paused: false },
		...{ stepping_back: false, turbo_mode: false, step_back_share: 25 },
		...{ step_back_for: null, step_back_over: [] },
		...over
	};
}
