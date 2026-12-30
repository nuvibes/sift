/* A delete carried out while its request waited is a row like a task's: its confirm's words for a
 * title, its note, and on a failure the count of files that stayed, with no Try again. */
import { afterEach, describe, expect, it } from 'vitest';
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

function deleted(state: Job['state'], error: string | null, maxAttempts: number): Job {
	return {
		...{ id: 'd1', state, name: 'Delete 3 files from disk', type: 'delete_files', attempts: 1 },
		...{ max_attempts: maxAttempts, created_at: 1_700_000_000, updated_at: 1_700_000_000 },
		...{ error, note: 'Deleted 1 file from disk.', parent_id: null, position: null, progress: 1 },
		...{ run_after: null, subject: null, subject_id: null, steps: null },
		...{ names: null, ending: null, later: null, waits_for_password: false, reason: error }
	};
}

const DECLARED: Declared = {
	columns: ['name', 'status', 'left', 'bar', 'count'].map((id) => ({ id, width: '1fr' })),
	actions: '4rem'
};

function draw(job: Job): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	const queue = { folded: false, isOpen: () => false } as unknown as Queue;
	drawn = mount(JobRow, {
		target: host,
		props: {
			...{ job, step: false, queue, compact: false, now: 1_700_000_100, unlocking: null },
			...{ onunlock: () => {}, onretry: () => {}, oncancel: () => {} }
		},
		context: new Map<unknown, unknown>([[COLUMNS, DECLARED]])
	});
	flushSync();
	return host;
}

function said(drawnRow: HTMLElement): string {
	return drawnRow.querySelector('.subject')?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
}

it('titles a finished delete in its confirm words and says what it did', () => {
	expect(said(draw(deleted('done', null, 0)))).toBe(
		'Delete 3 files from disk Deleted 1 file from disk.'
	);
});

it('says how many files failed on a delete that kept some, with no Try again', () => {
	const row = draw(deleted('failed', '2 files failed.', 0));
	expect(said(row)).toBe('Delete 3 files from disk');
	expect(row.querySelector('.expansion .why')?.textContent).toBe('2 files failed.');
	expect(row.querySelector('[aria-label^="Try again"]')).toBeNull();
});

describe('a folded row that failed', () => {
	const piece = (text: string, id: string | null = null) => ({
		...{ text, id, kind: id ? 'asset' : null, href: null, gone: false, rest: [], lead: '' }
	});
	const said = 'Deleted 99 files from disk. 1 file is open in another program and stayed.';
	const names = {
		...{ title: [], note: [], which: [] },
		reason: [
			piece('Deleted 99 files from disk. '),
			piece('orchid.mp4', 'f1'),
			piece(' is open in another program and stayed.')
		]
	};
	const why = (count: number) => {
		const steps = {
			...{ count, by_state: {}, at_least: false, cap: 1000, state: 'failed' as const },
			...{ subject: null, subject_id: null },
			failure: { name: 'Deleting a folder', reason: said, subject: null, attempts: 1 }
		};
		const row = draw({ ...deleted('failed', said, 0), steps, names });
		return row.querySelector('.expansion .why')?.textContent?.trim();
	};

	it('says its own line where the failure is its own, naming the file that stayed', () => {
		expect(why(0)).toBe(
			'Deleted 99 files from disk. orchid.mp4 is open in another program and stayed.'
		);
	});

	it("says a step's failure with the step's name", () => {
		expect(why(2)).toBe(`Deleting a folder failed: ${said}`);
	});
});

it('still offers Try again on a failed run that may be attempted', () => {
	const row = draw(deleted('failed', '2 files failed.', 3));
	expect(row.querySelector('[aria-label^="Try again"]')).not.toBeNull();
});

it('links the file a row names and lists the files it counts', () => {
	const link = { kind: 'asset', id: 'f1', name: 'orchid.mp4', gone: false, href: null };
	const words = { href: null, gone: false, rest: [], lead: '' };
	const row = draw({
		...deleted('failed', '2 files failed.', 0),
		name: 'Delete orchid.mp4 from disk',
		names: {
			title: [
				{ ...words, text: 'Delete ', kind: null, id: null },
				{ ...words, text: 'orchid.mp4', kind: 'asset', id: 'f1' },
				{ ...words, text: ' from disk', kind: null, id: null }
			],
			note: [],
			reason: [],
			which: [
				{ kind: 'failed', words: '2 files', entries: [link, { ...link, id: 'f2', name: 'b.mp4' }] }
			]
		}
	});

	expect(row.querySelector('.what a')?.getAttribute('href')).toBe('/asset/f1');
	expect(row.querySelector('.which summary')?.textContent).toBe('Show which');
	const listed = [...row.querySelectorAll('.which a')].map((one) => one.getAttribute('href'));
	expect(listed).toEqual(['/asset/f1', '/asset/f2']);
});
