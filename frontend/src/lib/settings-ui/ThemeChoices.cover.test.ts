/* Choosing an accent and the two fonts: what each choice saves, what a refusal puts back, and what
 * can be done with a saved color. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import {
	ACCENT_HEX_KEY,
	ACCENT_KEY,
	ACCENT_SWATCHES_KEY,
	FACE_BODY_KEY,
	FACE_DISPLAY_KEY,
	theme
} from '$lib/theme/theme.svelte';
import { pressWithMouse } from '../../test-setup';
import ThemeChoices from './ThemeChoices.svelte';

const mocks = vi.hoisted(() => ({ save: vi.fn(), show: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	saveSettings: mocks.save
}));

/** The color of your own in force. */
const CHOSEN = '#b4321e';
const ROW = ['#1450c8', '#2864c8', '#3c78c8'];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(ThemeChoices, { target: host });
	await settle();
}

const named = (one: Element) => (one.textContent ?? '').replace(/[^\x20-\x7e]/g, '').trim();
const accent = (name: string) =>
	[...host.querySelectorAll<HTMLElement>('[aria-label="Accent color"] [role="radio"]')].find(
		(one) => named(one).startsWith(name)
	)!;
const dots = () => [
	...host.querySelectorAll<HTMLElement>('[aria-label="Saved colors"] [role="radio"]')
];
const kept = () => dots().map((one) => one.getAttribute('aria-label'));

async function pressButton(words: string) {
	const button = [...document.querySelectorAll('button')].find((one) => named(one).endsWith(words));
	if (!button) throw new Error(`no button ${words}`);
	button.click();
	await settle();
}

/** Open a saved color's own menu, as a right-click on it does. */
async function menuOf(colour: string) {
	dots()
		.find((one) => one.getAttribute('aria-label') === colour)
		?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, button: 2 }));
	return vi.waitFor(() => {
		flushSync();
		const items = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
		if (items.length === 0) throw new Error('no menu yet');
		return (name: string) => items.find((one) => named(one).includes(name))!;
	});
}

beforeEach(() => {
	localStorage.clear();
	theme.forget();
	theme.follow({ [ACCENT_HEX_KEY]: CHOSEN });
	/* A color is only painted against the grounds the stylesheet names. */
	for (const ground of ['--p-bg', '--p-surface-3', '--p-surface-4']) {
		document.documentElement.style.setProperty(ground, '#101216');
	}
	mocks.save.mockResolvedValue(undefined);
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	theme.forget();
	vi.resetAllMocks();
	document.body.innerHTML = '';
	document.documentElement.removeAttribute('style');
});

describe('an accent', () => {
	it('is worn at once and saved by its name', async () => {
		await draw();

		accent('Green').click();
		flushSync();

		expect(accent('Green').getAttribute('aria-checked')).toBe('true');
		expect(mocks.save).toHaveBeenCalledExactlyOnceWith({ [ACCENT_KEY]: 'green' });
	});

	it('goes back to the one before when it is refused', async () => {
		mocks.save.mockRejectedValue(new Error('down'));
		await draw();
		const before = theme.accent;

		accent('Green').click();
		await settle();

		expect(theme.accent).toBe(before);
		expect(accent('Green').getAttribute('aria-checked')).toBe('false');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't save that setting", {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('of your own is painted as it is dragged, and saved once it is let go', async () => {
		await draw();
		accent('Custom').click();
		await settle();
		mocks.save.mockClear();
		const painted = () => document.documentElement.style.getPropertyValue('--p-accent');
		const before = painted();
		const hue = document.querySelector<HTMLInputElement>('[aria-label="Accent color: hue"]')!;

		hue.value = '120';
		hue.dispatchEvent(new Event('input', { bubbles: true }));
		await settle();
		expect(painted()).not.toBe(before);
		expect(mocks.save).not.toHaveBeenCalled();

		hue.dispatchEvent(new Event('change', { bubbles: true }));
		await settle();
		expect(mocks.save).toHaveBeenCalledExactlyOnceWith({
			[ACCENT_HEX_KEY]: expect.stringMatching(/^#[0-9a-f]{6}$/)
		});
		expect(theme.accentHex).not.toBe(CHOSEN);
	});
});

describe('saving a color', () => {
	async function openPicker() {
		await draw();
		accent('Custom').click();
		await settle();
		mocks.save.mockClear();
	}

	it('adds it to the row, and the same press then takes it out again', async () => {
		await openPicker();

		await pressButton('Save this color');
		expect(mocks.save).toHaveBeenLastCalledWith({ [ACCENT_SWATCHES_KEY]: [CHOSEN] });
		expect(kept()).toEqual([CHOSEN]);

		await pressButton('Remove from saved colors');
		expect(mocks.save).toHaveBeenLastCalledWith({ [ACCENT_SWATCHES_KEY]: [] });
		expect(kept()).toEqual([]);
	});

	it('says when it could not be saved, and keeps no dot for it', async () => {
		await openPicker();
		mocks.save.mockRejectedValue(new Error('down'));

		await pressButton('Save this color');

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't save that color", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(kept()).toEqual([]);
	});
});

describe('a saved color', () => {
	beforeEach(async () => {
		theme.follow({ [ACCENT_SWATCHES_KEY]: ROW });
		await draw();
	});

	it.each([
		['Move left', [ROW[1], ROW[0], ROW[2]]],
		['Move right', [ROW[0], ROW[2], ROW[1]]]
	])('is moved by %s in its menu', async (press, order) => {
		(await menuOf(ROW[1]))(press).click();
		await settle();

		expect(kept()).toEqual(order);
		expect(mocks.save).toHaveBeenCalledExactlyOnceWith({ [ACCENT_SWATCHES_KEY]: order });
	});

	it.each([
		['first', ROW[0], 'Move left'],
		['last', ROW[2], 'Move right']
	])('that is %s cannot be moved past the end', async (_which, colour, press) => {
		const item = await menuOf(colour);

		expect(item(press).getAttribute('aria-disabled')).toBe('true');
	});

	it('goes back where it was on Undo', async () => {
		(await menuOf(ROW[1]))('Remove').click();
		await settle();
		expect(kept()).toEqual([ROW[0], ROW[2]]);
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
			`Removed ${ROW[1]} from your saved colors`,
			expect.objectContaining({ action: expect.objectContaining({ label: 'Undo' }) })
		);

		mocks.show.mock.calls[0][1].action.run();
		await settle();

		expect(kept()).toEqual(ROW);
		expect(mocks.save).toHaveBeenLastCalledWith({ [ACCENT_SWATCHES_KEY]: ROW });
	});

	it('stays when it could not be removed', async () => {
		mocks.save.mockRejectedValue(new Error('down'));

		(await menuOf(ROW[1]))('Remove').click();
		await settle();

		expect(kept()).toEqual(ROW);
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't remove that color", {
			tone: 'error',
			failure: expect.anything()
		});
	});
});

it.each([
	['Main font', 'Manrope', { [FACE_DISPLAY_KEY]: 'manrope' }],
	['Secondary font', 'Sora', { [FACE_BODY_KEY]: 'sora' }]
])('saves the %s alone when it is chosen from its menu', async (label, face, saved) => {
	await draw();
	const chooser = host.querySelector(`.ui-select[aria-label="${label}"]`);

	pressWithMouse(chooser);
	await settle();
	pressWithMouse(
		[...document.querySelectorAll('.ui-select-item')].find((one) => named(one).endsWith(face))
	);
	await settle();

	expect(mocks.save).toHaveBeenCalledExactlyOnceWith(saved);
	expect(chooser?.textContent).toContain(face);
});
