/* How much Sift does at the same time: the numbers behind Edit, and the rows one answer hides. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';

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
const PREVIEWS = 'performance.generation_limit';
const SCANS = 'performance.scan_limit';
const READS = 'performance.share_reads_at_once';
const BUSY = 'performance.step_back_while_busy';

function entry(key: string, label: string, value: unknown, over: Partial<SettingEntry> = {}) {
	return { key, label, value, default: value, ...over } satisfies SettingEntry;
}

/* jsdom has no pointer capture; see `Select.svelte.test.ts` for why the menu needs it stubbed. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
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

/** The page over the stored numbers, where 0 is Automatic, with 18, 8, 12 and 2 behind it. */
async function draw(stored: Record<string, unknown> = {}): Promise<void> {
	const at = (key: string, otherwise: unknown) => stored[key] ?? otherwise;
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Performance',
			settings: [
				entry(WORKERS, 'Tasks at the same time', at(WORKERS, 0), {
					minimum: 0,
					maximum: 64,
					automatic_label: 'Automatic',
					automatic: { number: 18, highest: null, measured: true }
				}),
				entry(PREVIEWS, 'Previews at the same time', at(PREVIEWS, 0), {
					automatic: { number: 8, highest: null, measured: true }
				}),
				entry(SCANS, 'Scans at the same time', at(SCANS, 0), {
					automatic: { number: 4, highest: null, measured: false }
				}),
				entry(READS, 'Files read from a share', at(READS, 0), {
					automatic: { number: 4, highest: 8, measured: true }
				}),
				entry(BUSY, 'Do less while the computer is busy', false),
				entry(BUDGET, 'How much recognition uses', at(BUDGET, 'share'), {
					choices: ['share', 'threads'],
					choice_labels: ['A share of the processor', 'A set number']
				}),
				entry(SHARE, 'Share of the processor', at(SHARE, 0), {
					minimum: 0,
					maximum: 100,
					unit: '%',
					automatic: { number: 12, highest: null, measured: true }
				}),
				entry(THREADS, 'Files searched', at(THREADS, 0), {
					automatic: { number: 2, highest: null, measured: true }
				})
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

const control = (key: string) =>
	row(key)?.querySelector<HTMLInputElement>('.control input') as HTMLInputElement;
const chosen = (key: string) => row(key)?.querySelector('.ui-select')?.textContent?.trim();

async function pick(key: string, label: string): Promise<void> {
	pressWithMouse(row(key)?.querySelector<HTMLElement>('.ui-select') ?? null);
	await settle();
	const item = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
		one.textContent?.trim().startsWith(label)
	);
	expect(item, `no option labelled ${label}`).toBeTruthy();
	pressWithMouse(item);
	await settle();
}

it.each([
	[WORKERS, '18'],
	[PREVIEWS, '8'],
	[SCANS, '4'],
	[READS, '4'],
	[SHARE, '12']
])('greys %s on Automatic over the number in use', async (key, uses) => {
	await draw();
	await edit();
	expect(control(key).disabled).toBe(true);
	expect(control(key).value).toBe(uses);
	expect(chosen(key === SHARE ? BUDGET : key)).toMatch(/^Automatic/);
});

it('starts Manual from the number in use, and Automatic stores 0', async () => {
	await draw();
	await edit();
	await pick(WORKERS, 'Manual');
	expect(mocks.saveSettings).toHaveBeenLastCalledWith({ [WORKERS]: 18 });
	expect(control(WORKERS).disabled).toBe(false);
	expect(control(WORKERS).value).toBe('18');
	await type(WORKERS, '6');
	expect(mocks.saveSettings).toHaveBeenLastCalledWith({ [WORKERS]: 6 });
	expect(row(WORKERS)?.textContent).toContain("The benchmark's result is 18.");
	await pick(WORKERS, 'Automatic');
	expect(mocks.saveSettings).toHaveBeenLastCalledWith({ [WORKERS]: 0 });
	expect(control(WORKERS).disabled).toBe(true);
});

it('says where a number comes from, or what Automatic would use', async () => {
	await draw({ [SCANS]: 2, [SHARE]: 52 });
	await edit();
	expect(row(PREVIEWS)?.textContent).toContain("This is the benchmark's result.");
	expect(row(SCANS)?.textContent).toContain('Automatic would use 4.');
	expect(row(READS)?.textContent).toContain(
		"Automatic uses the benchmark's result for each network share, from 4 to 8."
	);
	expect(row(SHARE)?.textContent).toContain("The benchmark's result is 12%.");
});

it('makes recognition one choice of three, each saved whole', async () => {
	await draw();
	await edit();
	expect(row(THREADS)).toBeNull();
	await pick(BUDGET, 'A share of the processor');
	expect(mocks.saveSettings).toHaveBeenLastCalledWith({ [BUDGET]: 'share', [SHARE]: 12 });
	expect(control(SHARE).disabled).toBe(false);
	await pick(BUDGET, 'A set number');
	expect(mocks.saveSettings).toHaveBeenLastCalledWith({ [BUDGET]: 'threads', [THREADS]: 2 });
	expect(row(SHARE)).toBeNull();
	expect(control(THREADS).disabled).toBe(false);
	await pick(BUDGET, 'Automatic');
	expect(mocks.saveSettings).toHaveBeenLastCalledWith({ [BUDGET]: 'share', [SHARE]: 0 });
	expect(control(SHARE).disabled).toBe(true);
	expect(row(THREADS)).toBeNull();
});

it('takes a fixed number of 0 for the share, as the server does', async () => {
	await draw({ [BUDGET]: 'threads', [SHARE]: 52 });
	await edit();
	expect(chosen(BUDGET)).toMatch(/^A share of the processor/);
	expect(control(SHARE).value).toBe('52');
});

it('draws and saves only the number that belongs to the budget chosen', async () => {
	await draw({ [BUDGET]: 'threads', [THREADS]: 2 });
	await edit();
	expect(row(BUDGET)).not.toBeNull();
	expect(row(SHARE)).toBeNull();
	await type(THREADS, '3');
	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [THREADS]: 3 });
});

it('puts both answers back where a choice could not be saved', async () => {
	await draw({ [BUDGET]: 'threads', [THREADS]: 2 });
	await edit();
	mocks.saveSettings.mockRejectedValueOnce(new Error('refused'));
	await pick(BUDGET, 'Automatic');
	expect(chosen(BUDGET)).toMatch(/^A set number/);
	expect(control(THREADS).value).toBe('2');
});

it('answers a link to a number the budget hides by ringing the budget and saying why', async () => {
	await draw({ [BUDGET]: 'threads', [THREADS]: 2 });
	await expect(revealSetting(SHARE)).resolves.toBe(true);

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
		hiddenWhile('Share of the processor', 'How much recognition uses', 'A set number')
	);
	await vi.waitFor(() => expect(row(BUDGET)?.dataset.siftFound).toBe(''));
});

it('rings a number the budget does draw, saying nothing', async () => {
	await draw();
	await expect(revealSetting(SHARE)).resolves.toBe(true);
	await vi.waitFor(() => expect(row(SHARE)?.dataset.siftFound).toBe(''));
	expect(mocks.show).not.toHaveBeenCalled();
});
