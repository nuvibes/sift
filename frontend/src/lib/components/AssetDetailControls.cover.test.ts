/* The heart, the rating and the O counter beside a file: what a press sends and what is shown. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';

const mocks = vi.hoisted(() => ({ put: vi.fn(), show: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { put: mocks.put, get: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

import AssetDetailControls from './AssetDetailControls.svelte';
import { phoneWidth } from './common/phone-width.svelte';

/** What the server holds, changed by each write the way its own arithmetic would. */
let held: { asset_id: string; favorite: boolean; rating: number | null; o_count: number };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	held = { asset_id: 'a1', favorite: false, rating: null, o_count: 0 };
	mocks.put.mockImplementation(
		async (path: string, { body }: { body: Record<string, unknown> }) => {
			if (path.endsWith('/o-count')) {
				const next = { up: held.o_count + 1, down: held.o_count - 1, reset: 0 };
				held = { ...held, o_count: next[body.change as keyof typeof next] };
			} else held = { ...held, ...body };
			return held;
		}
	);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(oCount: number): Promise<void> {
	held.o_count = oCount;
	drawn = mount(AssetDetailControls, {
		target: host,
		props: { id: 'a1', favorite: false, rating: null, oCount }
	});
	await settle();
}

const counter = () => host.querySelector<HTMLButtonElement>('button[aria-label^="O counter: "]')!;

/** Open the counter's rows: the right button on a desktop, the press itself on a phone. */
async function openRows(): Promise<void> {
	if (phoneWidth.yes) pressWithMouse(counter());
	else counter().dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="menuitem"]')).not.toBeNull();
	});
}

function item(label: string): HTMLElement {
	const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
		one.textContent?.includes(label)
	);
	if (!found) throw new Error(`no row saying ${label}`);
	return found;
}

const sent = () => mocks.put.mock.calls.map(([path, { body }]) => [path, body]);

it('counts one more on a press, drawn and named before the server answers', async () => {
	await draw(0);
	expect(counter().getAttribute('aria-label')).toBe('O counter: 0');
	counter().click();
	flushSync();
	expect(counter().getAttribute('aria-label')).toBe('O counter: 1');
	await settle();
	expect(sent()).toEqual([['/assets/a1/o-count', { change: 'up' }]]);
});

it('puts the count back and says so when the server refuses', async () => {
	mocks.put.mockRejectedValue(new Error('offline'));
	await draw(4);
	counter().click();
	await settle();
	expect(counter().getAttribute('aria-label')).toBe('O counter: 4');
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't save the change", {
		tone: 'error',
		failure: expect.anything()
	});
});

it.each([
	['One more', 'up', 4],
	['One fewer', 'down', 2],
	['Reset the O counter', 'reset', 0]
])('offers %s on the right button', async (label, change, count) => {
	await draw(3);
	await openRows();
	item(label).click();
	await settle();
	expect(sent()).toEqual([['/assets/a1/o-count', { change }]]);
	expect(counter().getAttribute('aria-label')).toBe(`O counter: ${count}`);
});

it('takes nothing off a counter already at nought', async () => {
	await draw(0);
	await openRows();
	for (const label of ['One fewer', 'Reset the O counter']) {
		expect(item(label).getAttribute('aria-disabled')).toBe('true');
		item(label).click();
	}
	await settle();
	expect(mocks.put).not.toHaveBeenCalled();
	expect(item('One more').getAttribute('aria-disabled')).not.toBe('true');
});

it('opens the same rows from the press itself on a phone, counting nothing by it', async () => {
	phoneWidth.yes = true;
	await draw(3);
	await openRows();
	expect(mocks.put).not.toHaveBeenCalled();
	item('One fewer').click();
	await settle();
	expect(sent()).toEqual([['/assets/a1/o-count', { change: 'down' }]]);
	expect(counter().textContent).toContain('2');
});

it('saves the heart and the rating for this file', async () => {
	await draw(0);
	host.querySelector<HTMLButtonElement>('button[aria-label="Add to favorites"]')?.click();
	await settle();
	expect(host.querySelector('button[aria-label="Remove from favorites"]')).not.toBeNull();

	host.querySelector<HTMLButtonElement>('button[aria-label="This file: not rated"]')?.click();
	await settle();
	document.querySelector<HTMLButtonElement>('button[aria-label="1 star"]')?.click();
	await settle();

	expect(sent()).toEqual([
		['/assets/a1/favorite', { favorite: true }],
		['/assets/a1/rating', { rating: expect.any(Number) }]
	]);
	expect(host.querySelector('button[aria-label^="This file: 1 out of"]')).not.toBeNull();
});
