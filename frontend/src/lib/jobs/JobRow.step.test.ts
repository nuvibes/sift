/* A step under an opened family reads as a top row does: titled by what it is about, and a
 * finished one no longer says what it was doing. */
import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { Job } from './family';
import type { Queue } from './queue.svelte';
import { COLUMNS, type Declared } from '$lib/components/common/DataRows.svelte';
import JobRow from './JobRow.svelte';

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
});

function scan(state: Job['state'], note: string | null = null): Job {
	return {
		...{ id: 's1', state, name: 'Scanning folder', type: 'scan', attempts: 1, max_attempts: 3 },
		...{ created_at: 1_700_000_000, updated_at: 1_700_000_000, error: null, note },
		...{ parent_id: 'top', position: null, progress: 1, run_after: null, subject: 'Holiday' },
		...{
			subject_id: null,
			steps: null,
			names: null,
			ending: null,
			later: null,
			waits_for_password: false,
			reason: null
		}
	};
}

const DECLARED: Declared = {
	columns: ['name', 'status', 'left', 'bar', 'count'].map((id) => ({ id, width: '1fr' })),
	actions: '4rem'
};

function draw(job: Job): string {
	host = document.createElement('div');
	document.body.append(host);
	const queue = { folded: false, isOpen: () => false } as unknown as Queue;
	drawn = mount(JobRow, {
		target: host,
		props: {
			...{ job, step: true, queue, compact: false, now: 1_700_000_100, unlocking: null },
			...{ onunlock: () => {}, onretry: () => {}, oncancel: () => {} }
		},
		context: new Map<unknown, unknown>([[COLUMNS, DECLARED]])
	});
	flushSync();
	return host.querySelector('.subject')?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
}

it('titles a finished scan step by its folder and drops what it was doing', () => {
	const said = draw(scan('done', 'Found 3 new files.'));
	expect(said).not.toContain('Scanning folder');
	expect(said).toContain('Holiday');
	expect(said).toContain('Found 3 new files.');
});

it('says what a running scan step is doing beside its folder', () => {
	expect(draw(scan('running'))).toBe('Holiday Scanning folder');
});
