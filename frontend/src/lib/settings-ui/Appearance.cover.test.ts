/* The Appearance pane's own rows: what each choice saves, what a refusal says, and where a link to
 * a row that is not drawn lands. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { RAIL_DIVIDER } from '$lib/components/shell/nav';
import { rail } from '$lib/components/shell/rail-state.svelte';
import { RATING_SCALE_KEY } from '$lib/library/rating.svelte';
import { CLOCK_KEY } from '$lib/shell/clock.svelte';
import { motion, setMotionPreference } from '$lib/shell/motion.svelte';
import { IMPORTING_TILES_KEY, UNITS_KEY } from '$lib/theme/appearance.svelte';
import { ACCENT_HEX_KEY, ACCENT_SWATCHES_KEY } from '$lib/theme/theme.svelte';
import { pressWithMouse } from '../../test-setup';
import Appearance from './Appearance.svelte';
import { revealSetting } from './settings-anchor.svelte';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	setUnits: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: false } }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/theme/appearance.svelte', async (original) => ({
	...(await original<typeof import('$lib/theme/appearance.svelte')>()),
	appearance: { units: 'metric', load: async () => {}, setUnits: mocks.setUnits }
}));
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
/* The tile picture has its own test file. */
vi.mock('./TileMarksPicture.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const FIELDS = 'records.show_every_field';
const menu = (key: string, value: string, choices: string[], names: string[]): SettingEntry => ({
	key,
	value,
	default: value,
	label: key,
	choices,
	choice_labels: names
});
const ENTRIES: SettingEntry[] = [
	menu(RATING_SCALE_KEY, 'five', ['five', 'ten'], ['5 stars', '10 stars']),
	menu(CLOCK_KEY, '12', ['12', '24'], ['12-hour', '24-hour']),
	menu(UNITS_KEY, 'metric', ['metric', 'imperial'], ['Metric', 'Imperial']),
	{ key: FIELDS, value: false, default: false, label: 'Show every detail' },
	{ key: IMPORTING_TILES_KEY, value: false, default: false, label: 'Importing tiles' }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function pick(opener: Element | null | undefined, answer: string) {
	pressWithMouse(opener);
	await settle();
	const row = [...document.querySelectorAll('.ui-select-item')].find((one) =>
		one.textContent?.includes(answer)
	);
	if (!row) throw new Error(`no answer ${answer}`);
	pressWithMouse(row);
	await settle();
}

const control = (key: string) => document.getElementById(`${key}-control`);

beforeEach(async () => {
	mocks.fetchSettings.mockResolvedValue([{ name: 'Appearance', settings: ENTRIES }]);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.setUnits.mockResolvedValue(undefined);
	Element.prototype.scrollIntoView = vi.fn();
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
	rail.reset();
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn = mount(Appearance, { target: host });
	await settle();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	setMotionPreference('full');
	rail.reset();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the rows', () => {
	it.each([
		['how many stars a rating is drawn as', RATING_SCALE_KEY, '10 stars', 'ten'],
		['the clock times are written on', CLOCK_KEY, '24-hour', '24']
	])('save %s', async (_what, key, answer, saved) => {
		await pick(control(key), answer);

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [key]: saved });
	});

	it("save whether every detail of a person's record is drawn", async () => {
		control(FIELDS)?.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [FIELDS]: true });
		expect(control(FIELDS)?.getAttribute('aria-checked')).toBe('true');
	});

	it('save whether files being imported are drawn as tiles', async () => {
		control(IMPORTING_TILES_KEY)?.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [IMPORTING_TILES_KEY]: true });
	});

	it('change the units through the one store that holds them', async () => {
		await pick(control(UNITS_KEY), 'Imperial');

		expect(mocks.setUnits).toHaveBeenCalledExactlyOnceWith('imperial');
		expect(mocks.show).not.toHaveBeenCalled();
	});

	it("say when the units couldn't be saved", async () => {
		mocks.setUnits.mockRejectedValue(new Error('down'));

		await pick(control(UNITS_KEY), 'Imperial');

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("The units couldn't be saved", {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('reduce the motion at once, and then offer the way back to it', async () => {
		expect(host.textContent).toContain('Reduced motion to stop panels and menus sliding');

		await pick(
			[...host.querySelectorAll('.ui-select')].find((one) =>
				one.textContent?.includes('Full motion')
			),
			'Reduced motion'
		);

		expect(motion.reduced).toBe(true);
		expect(host.textContent).toContain('Full motion to let panels and menus slide');
	});
});

describe('the sidebar', () => {
	function drag(type: string, target: Element | null | undefined, clientY = 0) {
		const event = new Event(type, { bubbles: true, cancelable: true });
		const data = { effectAllowed: 'none', dropEffect: 'none', setData: () => {} };
		Object.defineProperty(event, 'dataTransfer', { value: data });
		Object.defineProperty(event, 'clientY', { value: clientY });
		target?.dispatchEvent(event);
		flushSync();
	}

	it('moves a page to its bottom when it is dragged below the line', async () => {
		const rule = () => rail.order.indexOf(RAIL_DIVIDER);
		expect(rail.order.indexOf('people')).toBeLessThan(rule());

		drag('dragstart', host.querySelector('[data-row="people"]'));
		drag('dragover', host.querySelector('li.rule'), 40);
		drag('drop', host.querySelector('li.rule'), 40);
		await settle();

		expect(rail.order.indexOf('people')).toBe(rule() + 1);
		expect(host.querySelector('li.rule')?.nextElementSibling?.textContent).toContain('People');
	});
});

describe('a link to a row that is not drawn', () => {
	it.each([
		[ACCENT_HEX_KEY, 'Choose a color of your own with Custom, among the accent colors.'],
		[
			ACCENT_SWATCHES_KEY,
			"Colors you save with Custom are listed here, and you haven't saved one yet."
		]
	])('rings the accents for %s and says why', async (key, sentence) => {
		await expect(revealSetting(key)).resolves.toBe(true);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence);
		expect(document.getElementById('appearance.theme_accent')?.dataset.siftFound).toBe('');
	});
});
