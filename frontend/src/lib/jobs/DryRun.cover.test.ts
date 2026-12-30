// SPDX-License-Identifier: AGPL-3.0-or-later
/* A task's dry run on its row: that one is going, and the last one's report laid out as rows. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import DryRun from './DryRun.svelte';
import { NOW, taskOf } from './testing-tasks';
import type { TaskView } from './tasks.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function draw(over: Partial<TaskView>): void {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(DryRun, {
		target: host,
		props: { task: taskOf('sort', 'Sort files', over), now: NOW }
	});
	flushSync();
}

async function report(): Promise<string> {
	host.querySelector('button')!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.report')).not.toBeNull();
	});
	return words(document.querySelector('.report'));
}

const ended = { ended_at: NOW - 180, seconds: 4 };

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	document.body.innerHTML = '';
});

it('says one is going, on the In progress chip', () => {
	draw({ dry_running: true });
	expect(words(host.querySelector('.badge'))).toBe('Dry run in progress');
	expect(host.querySelector('button')).toBeNull();
});

it('lays its report out: the sentence, each count, the first names, what cannot run', async () => {
	draw({
		dry_run: {
			...{ ...ended, outcome: 'done', said: 'x' },
			report: {
				headline: 'It would generate 1,576 thumbnails.',
				parts: [{ label: 'Thumbnails', count: 1576 }],
				named: 'The first files',
				names: ['clip.mp4'],
				more: 1575,
				cannot: ['Faces are turned off.']
			}
		}
	});
	expect(words(host.querySelector('button'))).toBe('Dry run 3 minutes ago');
	const said = await report();
	for (const one of ['It would generate', '1,576', 'clip.mp4', 'and 1,575 more'])
		expect(said).toContain(one);
	expect(said).toContain('Faces are turned off.');
	expect(said).toContain('Nothing was changed.');
});

it('says why one failed', async () => {
	draw({ dry_run: { ...ended, outcome: 'failed', said: 'The folder is gone.', report: null } });
	expect(words(host.querySelector('button'))).toBe('Dry run failed 3 minutes ago');
	expect(await report()).toBe('The folder is gone.');
});
