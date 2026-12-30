/* A first folder held for the benchmark: Skip is offered while the run goes on, pressing it
 * cancels the run's job, and the wall goes once the run has stopped, so the import goes on. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const post = vi.fn();
const fetchSelfTest = vi.fn();

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: (path: string) => post(path), put: vi.fn(), del: vi.fn() }
}));

vi.mock('$lib/shell/selftest', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/selftest')>()),
	fetchSelfTest: () => fetchSelfTest()
}));

import PerformanceHeld from './PerformanceHeld.svelte';
import { COPY } from './Performance.search';

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

const running = { running: true, seconds_left: 120, whole_timed: false, job_id: 'bench-1' };

beforeEach(() => {
	post.mockReset();
	fetchSelfTest.mockReset();
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
});

const skip = () =>
	[...host.querySelectorAll('button')].find((one) => one.textContent?.trim() === 'Skip');

it('offers Skip while the benchmark runs, and the import goes on once it is pressed', async () => {
	fetchSelfTest.mockResolvedValue(running);
	post.mockResolvedValue(undefined);
	instance = mount(PerformanceHeld, { target: host });
	await vi.waitFor(() => expect(skip()).toBeTruthy());
	expect(host.textContent).toContain(COPY.measure.skipHelp);
	expect(host.textContent, 'a first run: its limit').toContain('Up to 2 minutes left.');

	fetchSelfTest.mockResolvedValue({ ...running, running: false, seconds_left: null });
	skip()?.click();
	await vi.waitFor(() => expect(post).toHaveBeenCalledWith('/jobs/bench-1/cancel'));
	await vi.waitFor(() => {
		flushSync();
		expect(skip()).toBeUndefined();
	});
	expect(host.querySelector('[data-testid="benchmark-left"]')).toBeNull();
});

it('shows nothing when no benchmark runs', async () => {
	fetchSelfTest.mockResolvedValue({ ...running, running: false });
	instance = mount(PerformanceHeld, { target: host });
	await vi.waitFor(() => expect(fetchSelfTest).toHaveBeenCalled());
	flushSync();
	expect(host.querySelector('button')).toBeNull();
});
