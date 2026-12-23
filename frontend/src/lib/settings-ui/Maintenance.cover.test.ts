/* Maintenance over its real store: following a Cleanup task, what it says between two deletions,
 * how long quarantined files are kept, and where a link to a duplicates setting is sent. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { describeLastChecked } from '$lib/shell/updates.svelte';
import Maintenance from './Maintenance.svelte';
import { COPY } from './Maintenance.search';
import { drawnOn, revealSetting } from './settings-anchor.svelte';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	save: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: async () => [
		{
			name: 'Maintenance',
			settings: [
				{ key: 'quarantine.keep_days', value: 30, default: 30, label: 'Keep for', unit: 'days' },
				{ key: 'dedup.extra_copies', value: 'ask', default: 'ask', label: 'Extra copies' },
				{ key: 'dedup.distance', value: 4, default: 4, label: 'How alike' }
			]
		}
	],
	saveSettings: mocks.save
}));

const row = (over: object = {}) => ({
	name: 'orphans',
	title: 'Orphaned thumbnails',
	detail: 'Left behind.',
	lost: '',
	noun: 'thumbnail',
	nouns: 'thumbnails',
	count: 4,
	frees_bytes: 0,
	places: [],
	job: null,
	running: false,
	stale: false,
	surveyed_at: null,
	...over
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let leftovers: object[];
let jobs: object[];

async function settle() {
	for (let round = 0; round < 12; round += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn = mount(Maintenance, { target: host });
	await settle();
}

const said = () => host.textContent?.replace(/\s+/g, ' ') ?? '';
const asked = () => mocks.get.mock.calls.filter(([path]) => path === '/jobs').length;

beforeEach(() => {
	leftovers = [row()];
	jobs = [];
	mocks.save.mockResolvedValue(undefined);
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/tidy') return { leftovers, surveying: false };
		if (path === '/jobs') return { jobs };
		return { total: 0 };
	});
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it('asks how a Cleanup task stands every two seconds, until it has ended', async () => {
	vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
	leftovers = [row({ job: 'delete_orphans', running: true })];
	const job = { id: 'j1', state: 'running', progress: 0.25, note: '1 of 4', updated_at: 1 };
	jobs = [job];
	await draw();
	const bar = () => host.querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow');
	expect(asked()).toBe(1);
	expect(bar()).toBe('25');

	jobs = [{ ...job, progress: 0.5, note: '2 of 4' }];
	vi.advanceTimersByTime(1999);
	await settle();
	expect(asked()).toBe(1);
	vi.advanceTimersByTime(1);
	await settle();
	expect(asked()).toBe(2);
	expect(bar()).toBe('50');
	expect(said()).toContain('2 of 4');

	jobs = [{ ...job, state: 'done', progress: 1, note: '4 deleted' }];
	vi.advanceTimersByTime(2000);
	await settle();
	expect(bar()).toBeUndefined();
	vi.advanceTimersByTime(10_000);
	await settle();
	expect(asked()).toBe(3);
});

it('says what went and from where while there is more to delete', async () => {
	leftovers = [row(), row({ name: 'stale', title: 'Stale previews', count: 2 })];
	mocks.post.mockResolvedValue({
		leftovers: [row({ count: 0 }), leftovers[1]],
		surveying: false,
		removed: 4,
		queued: false
	});
	await draw();

	host
		.querySelector<HTMLElement>(`[aria-label="${COPY.deleteWhat('Orphaned thumbnails')}"]`)
		?.click();
	await settle();
	document.querySelector<HTMLElement>('[role="alertdialog"] .confirm')?.click();
	await settle();

	expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/tidy/orphans');
	expect(host.querySelector('.total')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		'4 thumbnails deleted from orphaned thumbnails.'
	);
	expect(said()).not.toContain(COPY.nothing);
});

it('says when the counts were last taken, by the oldest of them', async () => {
	const hour = 3600;
	const now = Math.floor(Date.now() / 1000);
	leftovers = [
		row({ surveyed_at: now - 2 * hour }),
		row({ name: 'stale', title: 'Stale previews', surveyed_at: now - 5 * hour })
	];

	await draw();

	expect(document.getElementById('maintenance.survey')?.textContent).toContain(
		COPY.survey.counted(describeLastChecked(now - 5 * hour))
	);
});

it('saves how long quarantined files are kept', async () => {
	await draw();
	const box = document.getElementById('quarantine.keep_days-control') as HTMLInputElement;
	expect(box.value).toBe('30');

	box.value = '14';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.dispatchEvent(new FocusEvent('blur'));
	await settle();

	expect(mocks.save).toHaveBeenCalledExactlyOnceWith({ 'quarantine.keep_days': 14 });
	expect(box.value).toBe('14');
});

describe('a link to a duplicates setting', () => {
	it.each([
		['dedup.extra_copies', 'Extra copies', '/organize/copies', COPY.copiesScreen],
		['dedup.distance', 'How alike', '/organize/duplicates', COPY.duplicatesScreen]
	])('sends %s to the screen it is set on', async (key, name, href, label) => {
		await draw();

		await expect(revealSetting(key)).resolves.toBe(false);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(drawnOn(name, { href, label }).because);
	});
});
