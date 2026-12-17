/* A benchmark's wait: the time left counts down every second to the run's end and never climbs,
 * and the press beside the bar cancels the run's job (Cancel, or Skip on a first folder). */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const post = vi.fn();

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: (path: string) => post(path), put: vi.fn(), del: vi.fn() }
}));

import PerformanceWait from './PerformanceWait.svelte';
import { COPY } from './Performance.search';

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;
const props = $state<{ left: number | null; jobId: string | null; stop: 'cancel' | 'skip' }>({
	left: 90,
	jobId: 'job-1',
	stop: 'cancel'
});

function draw(): void {
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(PerformanceWait, { target: host, props });
	flushSync();
}

const left = () => host.querySelector('[data-testid="benchmark-left"]')?.textContent?.trim();
const press = () => [...host.querySelectorAll('button')].find((one) => one.textContent?.trim());

beforeEach(() => {
	vi.useFakeTimers();
	post.mockReset();
	Object.assign(props, { left: 90, jobId: 'job-1', stop: 'cancel' });
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host?.remove();
	vi.useRealTimers();
});

it('counts down every second and never climbs when the server says more', () => {
	draw();
	expect(left()).toBe('1:30 left.');
	vi.advanceTimersByTime(3000);
	flushSync();
	expect(left()).toBe('1:27 left.');
	props.left = 200; // a later read that says more is not believed
	flushSync();
	expect(left()).toBe('1:27 left.');
	props.left = 20; // one that says less is
	flushSync();
	expect(left()).toBe('0:20 left.');
	vi.advanceTimersByTime(25_000);
	flushSync();
	expect(left()).toBe('Almost done.');
	expect(host.textContent).toContain(COPY.measure.quiet);
});

it("cancels the run's job, and Skip says what it does", async () => {
	post.mockResolvedValue(undefined);
	props.stop = 'skip';
	draw();
	expect(host.textContent).toContain(COPY.measure.skipHelp);
	expect(press()?.textContent?.trim()).toBe('Skip');
	press()?.click();
	await vi.waitFor(() => expect(post).toHaveBeenCalledWith('/jobs/job-1/cancel'));
});

it('says so when the cancel is refused, and offers no press without a job', async () => {
	post.mockRejectedValue(new Error('no'));
	draw();
	expect(press()?.textContent?.trim()).toBe('Cancel');
	press()?.click();
	await vi.waitFor(() => expect(host.textContent).toContain(COPY.measure.cannotCancel));
	unmount(instance!);
	host.remove();
	props.jobId = null;
	draw();
	expect(host.querySelector('button')).toBeNull();
});
