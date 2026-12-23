/* The GPU block while its support is on the way down. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	watch: {
		running: true,
		waiting: false,
		fraction: 0.4,
		status: '',
		outcome: null as string | null,
		resume: async () => {}
	}
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$lib/jobs/accelerator.svelte', () => ({ accelWatch: mocks.watch }));

import GraphicsCard from './GraphicsCard.svelte';
import { COPY } from './GraphicsCard.search';
import { GraphicsCardState } from './graphics-card-state.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.get.mockResolvedValue({
		already_capable: false,
		card: null,
		download_bytes: 1_300_000_000,
		installed: false,
		job_id: 'j1',
		peak_bytes: 0,
		supported: true,
		version: '1.0'
	});
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function draw(waiting: boolean, status: string): Promise<void> {
	Object.assign(mocks.watch, { waiting, status });
	drawn = mount(GraphicsCard, { target: host, props: { card: new GraphicsCardState() } });
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

const names = () => [...host.querySelectorAll('.name')].map((one) => one.textContent?.trim());

it('draws a download as a bar with where it has got to, and offers no second one', async () => {
	await draw(false, '40%: unpacking');

	const bar = host.querySelector('[role="progressbar"]');
	expect(bar?.getAttribute('aria-label')).toBe(COPY.downloading);
	expect(bar?.getAttribute('aria-valuenow')).toBe('40');
	expect(names()).toContain(COPY.downloadingNow);
	expect(host.textContent).toContain('40%: unpacking');
	expect(host.textContent).toContain(COPY.leave);
	expect(names()).not.toContain(COPY.install.label);
});

it('says a download nothing has picked up yet is queued, not downloading', async () => {
	await draw(true, 'Next to start');
	expect(names()).toContain(COPY.waiting);
	expect(names()).not.toContain(COPY.downloadingNow);
	expect(host.textContent).toContain('Next to start');
});
