/* What each choice about stash-box fields sends, and what is shown when it is refused. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { SettingEntry } from '$lib/settings-ui/settings';
import { noServerAt, pressWithMouse } from '../../test-setup';

// How the task stands is read with its When, and is no part of these tests.
noServerAt('/api/jobs');

const mocks = vi.hoisted(() => ({ fetchSettings: vi.fn(), saveSettings: vi.fn() }));

vi.mock('$lib/jobs/tasks.svelte', () => ({
	taskList: {
		row: () => undefined,
		pressing: {},
		failed: false,
		ensure: async () => {},
		setWhen: async () => {}
	},
	pressTask: vi.fn(async () => true)
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));

import Enrichment from './Enrichment.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';

const NAME = 'enrich.person.name';
const TAGS = 'enrich.asset.tags';
const CERTAIN = 'stash_boxes.apply_certain';

function rule(key: string, label: string): SettingEntry {
	return {
		key,
		label,
		value: 'merge',
		default: 'merge',
		choices: ['skip', 'merge', 'overwrite'],
		choice_labels: ['Leave alone', 'Fill in what is missing', 'Replace what is there']
	};
}

let host: HTMLElement;
const drawn: Record<string, unknown>[] = [];

beforeEach(() => {
	Element.prototype.setPointerCapture = vi.fn();
	Element.prototype.releasePointerCapture = vi.fn();
	Element.prototype.hasPointerCapture = vi.fn(() => false);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Stash-boxes',
			settings: [
				{ key: 'stash_boxes.scan', label: 'Match files', value: true, default: false },
				{ key: CERTAIN, label: 'Confirm exact matches', value: false, default: false },
				rule(NAME, 'Name'),
				rule(TAGS, 'Tags')
			]
		}
	]);
	host = document.createElement('div');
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

async function draw(): Promise<void> {
	drawn.push(mount(Enrichment, { target: host, props: {} }));
	drawn.push(mount(DrilldownPage, { target: host, props: { behind: 'Stash-boxes' } }));
	await settle();
}

const master = () => host.querySelector<HTMLElement>('.ui-select[aria-label="For every field"]');
const control = (key: string) => host.querySelector<HTMLElement>(`[id="${key}-control"]`);

async function choose(trigger: HTMLElement | null, label: string): Promise<void> {
	expect(trigger).not.toBeNull();
	pressWithMouse(trigger!);
	await settle();
	const item = [...document.body.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === label
	);
	expect(item).toBeDefined();
	pressWithMouse(item!);
	await settle();
}

async function openRules(): Promise<void> {
	expect(drilldown.reveal(NAME)).toBe(true);
	await settle();
}

it('sets every field with one choice, in one request', async () => {
	await draw();
	await choose(master(), 'Leave alone');

	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [NAME]: 'skip', [TAGS]: 'skip' });
	expect(master()?.textContent).toContain('Leave alone');
	await openRules();
	expect(control(NAME)?.textContent).toContain('Leave alone');
	expect(control(TAGS)?.textContent).toContain('Leave alone');
});

it('puts every field back when that one request is refused', async () => {
	mocks.saveSettings.mockRejectedValue(new Error('offline'));
	await draw();
	await choose(master(), 'Leave alone');

	expect(mocks.saveSettings).toHaveBeenCalledOnce();
	expect(master()?.textContent).toContain('Fill in what is missing');
	await openRules();
	expect(control(NAME)?.textContent).toContain('Fill in what is missing');
	expect(control(TAGS)?.textContent).toContain('Fill in what is missing');
});

it('sends one field alone when it is chosen by itself, and reads as mixed after', async () => {
	await draw();
	await openRules();
	await choose(control(TAGS), 'Replace what is there');

	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [TAGS]: 'overwrite' });
	expect(control(NAME)?.textContent).toContain('Fill in what is missing');
	drilldown.close();
	await settle();
	expect(master()?.textContent).toContain('Custom');
});

it('saves a switch pressed on the More settings page', async () => {
	await draw();
	host.querySelector<HTMLButtonElement>('[id="stash-boxes.more"] button')?.click();
	await settle();
	control(CERTAIN)?.click();
	await settle();

	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [CERTAIN]: true });
	expect(control(CERTAIN)?.getAttribute('aria-checked')).toBe('true');
});
