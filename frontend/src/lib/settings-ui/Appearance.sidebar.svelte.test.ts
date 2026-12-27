/* The Appearance pane mounted: the sidebar's rows shown, hidden, moved and reset from here, and the
 * tile-size note a guest is told. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { rail } from '$lib/components/shell/rail-state.svelte';

const mocks = vi.hoisted(() => ({
	session: { isAdmin: true },
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	setUnits: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/theme/appearance.svelte', async (original) => {
	const real = await original<typeof import('$lib/theme/appearance.svelte')>();
	return {
		...real,
		appearance: { units: 'metric', load: async () => {}, setUnits: mocks.setUnits }
	};
});
vi.mock('$lib/theme/theme.svelte', async (original) => {
	const real = await original<typeof import('$lib/theme/theme.svelte')>();
	real.theme.load = async () => {};
	return real;
});
vi.mock('$lib/grid/tile-marks.svelte', async (original) => {
	const real = await original<typeof import('$lib/grid/tile-marks.svelte')>();
	real.tileMarks.load = async () => {};
	return real;
});
/* The pickers and the tile picture have their own test files. */
vi.mock('./ThemeChoices.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./TileMarksPicture.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

import Appearance from './Appearance.svelte';
import { TILE_SIZE_NOTE } from '$lib/settings-ui/SharingLegend.svelte';

const UNITS = 'records.units';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) {
		flushSync();
		await tick();
	}
	flushSync();
}

async function show() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Appearance, { target: host });
	await settle();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const order = () =>
	[...host.querySelectorAll<HTMLElement>('ul.rows li')].map((row) =>
		row.classList.contains('rule')
			? '|'
			: (row.querySelector('[data-row]')?.getAttribute('data-row') ?? '')
	);
const handle = (id: string) => host.querySelector<HTMLButtonElement>(`[data-row="${id}"]`)!;

function key(target: HTMLElement, name: string, alt = true): KeyboardEvent {
	const event = new KeyboardEvent('keydown', {
		key: name,
		altKey: alt,
		bubbles: true,
		cancelable: true
	});
	target.dispatchEvent(event);
	flushSync();
	return event;
}

function drag(type: string, target: Element, clientY = 0) {
	const event = new Event(type, { bubbles: true, cancelable: true });
	const data = { effectAllowed: 'none', dropEffect: 'none', setData: () => {} };
	Object.defineProperty(event, 'dataTransfer', { value: data });
	Object.defineProperty(event, 'clientY', { value: clientY });
	target.dispatchEvent(event);
	flushSync();
	return event;
}

beforeEach(() => {
	vi.clearAllMocks();
	mocks.session.isAdmin = true;
	rail.reset();
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'appearance',
			settings: [
				{
					key: UNITS,
					value: 'metric',
					label: 'Measurements',
					choices: ['metric', 'imperial'],
					choice_labels: ['Metric', 'Imperial']
				}
			]
		}
	]);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
	rail.reset();
});

describe('the sidebar, arranged from here', () => {
	it('lists every page in the sidebar order, with the rule among them', async () => {
		await show();

		expect(order().slice(0, 3)).toEqual(['browse', 'people', 'sites']);
		expect(order()).toContain('|');
	});

	it('hides a page with its switch and shows it again', async () => {
		await show();
		const toggle = () =>
			host.querySelector<HTMLButtonElement>('[aria-label="Show Tags in the sidebar"]')!;

		toggle().click();
		await settle();
		expect(rail.shows('tags')).toBe(false);

		toggle().click();
		await settle();
		expect(rail.shows('tags')).toBe(true);
	});

	it('moves a row with Alt and an arrow, and keeps the focus on it', async () => {
		await show();

		const pressed = key(handle('people'), 'ArrowDown');
		await settle();

		expect(pressed.defaultPrevented).toBe(true);
		expect(order().slice(0, 3)).toEqual(['browse', 'sites', 'people']);
		await vi.waitFor(() => expect(document.activeElement).toBe(handle('people')));
	});

	it('leaves a plain arrow to the page', async () => {
		await show();

		const pressed = key(handle('people'), 'ArrowDown', false);

		expect(pressed.defaultPrevented).toBe(false);
		expect(order().slice(0, 3)).toEqual(['browse', 'people', 'sites']);
	});

	it('moves a row dragged by its grip past the row it is held below', async () => {
		await show();
		const sites = handle('sites').closest('li') as HTMLElement;

		drag('dragstart', handle('people'));
		const over = drag('dragover', sites, 40);
		drag('drop', sites, 40);
		drag('dragend', handle('people'));
		await settle();

		expect(over.defaultPrevented).toBe(true);
		expect(order().slice(0, 3)).toEqual(['browse', 'sites', 'people']);
	});

	/* What comes under a still pointer as the rows slide: the row itself, or the list between two. */
	it.each([
		['the row itself', () => handle('people').closest('li')!],
		['a gap between two rows', () => host.querySelector('ul.rows')!]
	])('takes a row let go as %s comes under the pointer, and leaves it there', async (_, under) => {
		await show();

		drag('dragstart', handle('people'));
		drag('dragover', handle('sites').closest('li')!, 40);
		const entered = drag('dragenter', under(), 40);
		const over = drag('dragover', under(), 40);
		const dropped = drag('drop', under(), 40);
		await settle();

		expect(entered.defaultPrevented).toBe(true);
		expect(over.defaultPrevented).toBe(true);
		expect(dropped.defaultPrevented).toBe(true);
		expect(order().slice(0, 3)).toEqual(['browse', 'sites', 'people']);
	});

	it('takes no drop with nothing picked up', async () => {
		await show();
		const sites = handle('sites').closest('li') as HTMLElement;

		const entered = drag('dragenter', sites, 40);
		const over = drag('dragover', sites, 40);
		const dropped = drag('drop', sites, 40);

		expect(entered.defaultPrevented).toBe(false);
		expect(over.defaultPrevented).toBe(false);
		expect(dropped.defaultPrevented).toBe(false);
	});

	it('is reset to the order Sift started with, and the press is off until something moved', async () => {
		await show();
		const reset = () =>
			host.querySelector<HTMLButtonElement>('button[aria-label="Reset the sidebar"]')!;
		expect(reset().disabled).toBe(true);

		rail.hide('tags');
		await settle();
		expect(reset().disabled).toBe(false);
		reset().click();
		await settle();

		expect(rail.shows('tags')).toBe(true);
		expect(reset().disabled).toBe(true);
	});

	it('says Settings is always shown, with no switch', async () => {
		await show();

		const settings = handle('settings').closest('li') as HTMLElement;
		expect(words(settings)).toContain('Always shown');
		expect(settings.querySelector('[role="switch"]')).toBeNull();
	});
});

describe('the tile-size note', () => {
	it('is said on its own to a guest, who has no sharing legend', async () => {
		mocks.session.isAdmin = false;
		await show();

		expect(host.textContent).toContain(TILE_SIZE_NOTE);
	});
});
