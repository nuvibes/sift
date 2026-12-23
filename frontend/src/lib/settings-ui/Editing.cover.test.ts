import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const wire = vi.hoisted(() => ({ fetchSettings: vi.fn(), saveSettings: vi.fn() }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	...wire
}));

import { pressWithMouse } from '../../test-setup';
import Editing from './Editing.svelte';
import { COPY } from './Editing.search';

const GIF = {
	key: 'edit.gif_format',
	value: 'gif',
	default: 'gif',
	label: 'GIF format',
	choices: ['gif', 'webp'],
	choice_labels: ['GIF', 'WebP']
};
const SMALL = {
	key: 'compress.target_small_mb',
	value: 10,
	default: 10,
	label: 'Small',
	minimum: 1,
	maximum: 4000
};

let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	/* jsdom has no pointer capture, and the menu releases it on the way down. */
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, configurable: true });
		}
	}
	wire.fetchSettings.mockReset().mockResolvedValue([{ name: 'Editing', settings: [GIF, SMALL] }]);
	wire.saveSettings.mockReset().mockResolvedValue(undefined);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

const until = <T>(find: () => T | null | undefined): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

function draw(): void {
	drawn = mount(Editing, { target: document.body }) as Record<string, unknown>;
}

it('saves the format picked for a GIF under its own setting', async () => {
	draw();
	pressWithMouse(
		await until(() => document.querySelector<HTMLElement>('[id="edit.gif_format"] .ui-select'))
	);
	const webp = await until(() =>
		[...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
			one.textContent?.includes('WebP')
		)
	);
	pressWithMouse(webp);

	expect(wire.saveSettings).toHaveBeenCalledExactlyOnceWith({ 'edit.gif_format': 'webp' });
});

it('saves a size typed for a smaller copy under its own setting', async () => {
	draw();
	const box = await until(() =>
		document.querySelector<HTMLInputElement>('[id="compress.target_small_mb"] input')
	);
	box.focus();
	box.value = '25';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	box.blur();
	flushSync();

	expect(wire.saveSettings).toHaveBeenCalledExactlyOnceWith({ 'compress.target_small_mb': 25 });
});

it('says the settings could not be loaded, and draws no control', async () => {
	wire.fetchSettings.mockRejectedValue(new Error('no answer'));
	draw();

	await until(() => document.body.textContent?.includes(COPY.cannotLoad));
	expect(document.querySelector('input, .ui-select')).toBeNull();
});
