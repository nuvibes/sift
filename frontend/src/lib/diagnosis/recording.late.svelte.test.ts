// SPDX-License-Identifier: AGPL-3.0-or-later
/* A kept recording read slowly: the one pressed last is the one shown, and a recording started
 * since shows none. */
import { beforeEach, expect, it, vi } from 'vitest';

import type { Collector } from './collector';

const held = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	API_PREFIX: '/api',
	api: { get: held.get, post: held.post },
	fetchInSession: vi.fn(async () => ({ ok: false }))
}));

const { recorder } = await import('./recording.svelte');

let out: Record<string, { land: (answer: unknown) => void; refuse: (why: Error) => void }>;

beforeEach(() => {
	out = {};
	recorder.shown = null;
	recorder.failed = false;
	recorder.unread = false;
	held.get.mockImplementation((path: string) =>
		path === '/diagnosis'
			? Promise.resolve({ running: null, kept: [] })
			: new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
					out[path] = { land, refuse };
				})
	);
});

it('shows the one pressed last, whichever is read first', async () => {
	const first = recorder.open('r1');
	const second = recorder.open('r2');
	out['/diagnosis/r2'].land({ id: 'r2' });
	await second;
	out['/diagnosis/r1'].land({ id: 'r1' });
	await first;
	expect(recorder.shown?.id).toBe('r2');
});

it('says nothing of a failure to read the one no longer wanted', async () => {
	const first = recorder.open('r1');
	const second = recorder.open('r2');
	out['/diagnosis/r2'].land({ id: 'r2' });
	await second;
	out['/diagnosis/r1'].refuse(new Error('offline'));
	await first;
	expect(recorder.unread).toBe(false);

	const wanted = recorder.open('r3');
	out['/diagnosis/r3'].refuse(new Error('offline'));
	await wanted;
	expect(recorder.unread, 'the one still wanted is said').toBe(true);
});

it('shows none once a recording has started, nor over the verdict of the one stopped', async () => {
	const collector = { start: vi.fn(), stop: vi.fn(() => ({})) } as unknown as Collector;
	held.post.mockResolvedValue({ id: 'r3', most_seconds: 300, routes: [], started_at: '' });
	const first = recorder.open('r1');
	await recorder.start(collector);
	out['/diagnosis/r1'].land({ id: 'r1' });
	await first;
	expect(recorder.shown).toBeNull();

	const again = recorder.open('r2');
	await recorder.stop();
	expect(recorder.shown?.id).toBe('r3');
	out['/diagnosis/r2'].land({ id: 'r2' });
	await again;
	expect(recorder.shown?.id).toBe('r3');
});
