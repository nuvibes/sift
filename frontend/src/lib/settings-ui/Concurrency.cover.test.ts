/* How much Sift does at the same time: the numbers behind Edit, and the rows one answer hides. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { SettingEntry } from '$lib/settings-ui/settings';

const mocks = vi.hoisted(() => ({ fetchSettings: vi.fn(), saveSettings: vi.fn(), show: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));

import Concurrency from './Concurrency.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { COPY } from './Performance.search';
import { drilldown } from './drilldown.svelte';
import { hiddenWhile, revealSetting } from './settings-anchor.svelte';

const BUDGET = 'faces.machine_budget';
const SHARE = 'faces.core_share';
const THREADS = 'faces.thread_count';
const WORKERS = 'performance.worker_count';
const BUSY = 'performance.step_back_while_busy';

function entry(key: string, label: string, value: unknown, over: Partial<SettingEntry> = {}) {
	return { key, label, value, default: value, ...over } satisfies SettingEntry;
}

let host: HTMLElement;
const drawn: Record<string, unknown>[] = [];

beforeEach(() => {
	Element.prototype.scrollIntoView = vi.fn();
	mocks.saveSettings.mockResolvedValue(undefined);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
});

afterEach(() => {
	for (const one of drawn.splice(0)) unmount(one);
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(budget: string): Promise<void> {
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Performance',
			settings: [
				entry(WORKERS, 'Tasks at the same time', 4),
				entry(BUSY, 'Do less while the computer is busy', false),
				entry(BUDGET, 'How much recognition may use', budget, {
					choices: ['share', 'threads', 'nightly'],
					choice_labels: ['A share of the processor', 'A set number', 'Quiet hours only']
				}),
				entry(SHARE, 'Share of the processor', 50),
				entry(THREADS, 'Threads', 2)
			]
		}
	]);
	drawn.push(mount(Concurrency, { target: host }));
	drawn.push(mount(DrilldownPage, { target: host, props: { behind: 'Performance' } }));
	await settle();
}

async function edit(): Promise<void> {
	host.querySelector<HTMLButtonElement>(`button[aria-label="${COPY.much.editLabel}"]`)?.click();
	await settle();
}

const row = (key: string) => host.querySelector<HTMLElement>(`[id="${key}"]`);

async function type(key: string, value: string): Promise<void> {
	const box = row(key)?.querySelector<HTMLInputElement>('input');
	expect(box).toBeTruthy();
	box!.value = value;
	box!.dispatchEvent(new Event('input', { bubbles: true }));
	box!.dispatchEvent(new FocusEvent('blur'));
	await settle();
}

it('saves a number changed on the page behind Edit', async () => {
	await draw('share');
	expect(row(WORKERS)).toBeNull();
	await edit();
	await type(WORKERS, '6');
	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [WORKERS]: 6 });
});

it('draws and saves only the number that belongs to the budget chosen', async () => {
	await draw('threads');
	await edit();
	expect(row(BUDGET)).not.toBeNull();
	expect(row(SHARE)).toBeNull();
	await type(THREADS, '3');
	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [THREADS]: 3 });
	expect(host.querySelector('[data-testid="quiet-hours-link"]')).toBeNull();
});

it('points at quiet hours only while recognition waits for them', async () => {
	await draw('nightly');
	await edit();
	const line = host.querySelector('[data-testid="quiet-hours-link"]');
	expect(line?.textContent).toContain(COPY.much.quietHours);
	expect(line?.querySelector('a')?.getAttribute('href')).toContain('tasks.quiet-hours');
	expect(row(SHARE)).toBeNull();
	expect(row(THREADS)).toBeNull();
});

it('answers a link to a number the budget hides by ringing the budget and saying why', async () => {
	await draw('threads');
	await expect(revealSetting(SHARE)).resolves.toBe(true);

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
		hiddenWhile('Share of the processor', 'How much recognition may use', 'A set number')
	);
	await vi.waitFor(() => expect(row(BUDGET)?.dataset.siftFound).toBe(''));
});

it('rings a number the budget does draw, saying nothing', async () => {
	await draw('share');
	await expect(revealSetting(SHARE)).resolves.toBe(true);
	await vi.waitFor(() => expect(row(SHARE)?.dataset.siftFound).toBe(''));
	expect(mocks.show).not.toHaveBeenCalled();
});
