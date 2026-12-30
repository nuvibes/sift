/* A benchmark's wait: the time left counts down every second between the server's answers,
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
const props = $state<{
	left: number | null;
	read?: unknown;
	jobId: string | null;
	stop: 'cancel' | 'skip';
	most?: boolean;
}>({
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
	Object.assign(props, { left: 90, read: undefined, jobId: 'job-1', stop: 'cancel', most: false });
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host?.remove();
	vi.useRealTimers();
});

it('counts down every second, and each answer of the server sets it again', () => {
	draw();
	expect(left()).toBe('2 minutes left.');
	vi.advanceTimersByTime(31_000);
	flushSync();
	expect(left()).toBe('Under a minute left.');
	props.left = 200;
	flushSync();
	expect(left()).toBe('4 minutes left.');
	props.left = 20;
	flushSync();
	expect(left()).toBe('Under a minute left.');
	vi.advanceTimersByTime(25_000);
	flushSync();
	expect(left()).toBe('Under a minute left.');
	expect(host.textContent).not.toContain(COPY.measure.quiet);
});

it('takes the same figure said again as a correction, and says Calculating without one', () => {
	props.read = 1;
	draw();
	vi.advanceTimersByTime(40_000);
	flushSync();
	expect(left()).toBe('Under a minute left.');
	props.read = 2;
	flushSync();
	expect(left()).toBe('2 minutes left.');
	props.left = null;
	flushSync();
	expect(left()).toBe('Time left: Calculating');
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

it('says up to where the figure is the most a run can take', () => {
	Object.assign(props, { left: 540, most: true });
	draw();
	expect(left()).toBe('Up to 9 minutes left.');
	vi.advanceTimersByTime(480_000);
	flushSync();
	expect(left()).toBe('Up to 1 minute left.');
	vi.advanceTimersByTime(30_000);
	flushSync();
	expect(left()).toBe('Under a minute left.');
});
