import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { page } from '$app/state';

const KEY = 'sift.screen-bar.ends.1';

let stop = () => {};

beforeEach(() => vi.resetModules());

afterEach(() => {
	stop();
	localStorage.removeItem(KEY);
	Reflect.deleteProperty(page, 'route');
});

/** The width the bar lays out for on its first screen, with this kept from an earlier sitting. */
async function startsAt(kept: string): Promise<number> {
	localStorage.setItem(KEY, kept);
	const { screenBar } = await import('./screen-bar.svelte');
	stop = screenBar.watchRoom(document.createElement('header'));
	Object.assign(page, { route: { id: '/browse' } });
	screenBar.publish(Symbol('browse'), {});
	return screenBar.barEnd;
}

it('starts from the widths this browser kept', async () => {
	expect(await startsAt('{"/browse":420}')).toBe(420);
});

it('starts with none, and still opens, where what was kept cannot be read', async () => {
	expect(await startsAt('{"/browse":42')).toBe(0);
});
