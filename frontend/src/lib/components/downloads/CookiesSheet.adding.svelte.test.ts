// SPDX-License-Identifier: AGPL-3.0-or-later
/* The ways a cookies file reaches the sheet, and what happens to it: a drop, a paste once typing
 * stops, a Site chosen first, and a save that was refused. The file's text here is made up. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';
import CookiesSheet from './CookiesSheet.svelte';

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const SITE = {
	key: 'tidewater',
	name: 'Tidewater',
	hosts: ['tidewater.example'],
	cookies: 'required',
	cookies_why: null
};
const GOOD = { cookies: 4, domains: ['tidewater.example'], expires_at: null, expired: false };
const FILE = '# made up for this test';

let drawn: Record<string, unknown> | undefined;
let read: object;

beforeEach(() => {
	vi.useFakeTimers();
	read = GOOD;
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/supported-sites'
			? [SITE, { ...SITE, key: 'marchfield', name: 'Marchfield' }]
			: []) as never);
	vi.spyOn(api, 'post').mockImplementation((async (path: string) =>
		path.endsWith('/preview') ? read : {}) as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.restoreAllMocks();
});

async function settle(ms = 0): Promise<void> {
	flushSync();
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

async function draw(props: object = {}) {
	const held = reactiveProps({
		open: true,
		site: 'tidewater' as string | null,
		onsaved: vi.fn(),
		...props
	});
	drawn = mount(CookiesSheet, { target: document.body, props: held as never });
	await settle();
	return held;
}

const box = () => document.querySelector('textarea')!;
const save = () =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
		/^Save/.test(words(one))
	)!;
const asked = () => vi.mocked(api.post).mock.calls.map(([path]) => path);

function type(text: string): void {
	box().value = text;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function drop(kind: string, file?: File): Event {
	const event = new Event(kind, { bubbles: true, cancelable: true });
	Object.assign(event, { dataTransfer: { files: file ? [file] : [], types: ['Files'] } });
	document.querySelector('.drop')!.dispatchEvent(event);
	flushSync();
	return event;
}

describe('a file', () => {
	it('dropped is read without a press, and nothing is saved by it', async () => {
		await draw();
		expect(drop('dragover').defaultPrevented).toBe(true);
		drop('dragleave');
		drop('drop', new File([FILE], 'tidewater.txt'));
		await vi.waitFor(() => expect(box().value).toBe(FILE));
		await settle();
		expect(api.post).toHaveBeenCalledWith('/site-connections/preview', {
			body: { site: 'tidewater', cookie: FILE }
		});
		expect(asked()).toHaveLength(1);
		expect(save().disabled).toBe(false);
	});

	it('typed in is asked about once, when the typing stops', async () => {
		await draw();
		type('# one');
		await settle(200);
		type('# one two');
		await settle(399);
		expect(asked()).toEqual([]);
		await settle(1);
		expect(asked()).toEqual(['/site-connections/preview']);
	});

	it('taken out again leaves nothing to save', async () => {
		await draw();
		type(FILE);
		await settle(400);
		expect(save().disabled).toBe(false);
		type('  ');
		expect(save().disabled).toBe(true);
		await settle(400);
		expect(asked()).toHaveLength(1);
		expect(document.querySelector('.readback')).toBeNull();
	});
});

describe('Save', () => {
	it('sends it, tells the page which Site, and shuts the sheet', async () => {
		const props = await draw();
		type(` ${FILE} `);
		await settle(400);
		save().click();
		await settle();
		expect(vi.mocked(api.post).mock.calls.at(-1)?.[1]?.body).toMatchObject({
			site: 'tidewater',
			cookie: FILE
		});
		expect(props.onsaved).toHaveBeenCalledWith('tidewater');
		expect(props.open).toBe(false);
	});

	it('refused says why under the box, and keeps the sheet open', async () => {
		const props = await draw({ retry: 'd1' });
		type(FILE);
		await settle(400);
		vi.mocked(api.post).mockRejectedValue(new ApiError(409, 'locked', 'Enter your password first'));
		save().click();
		await settle();
		expect(words(document.body)).toContain('Enter your password first');
		expect(props.open).toBe(true);
		expect(props.onsaved).not.toHaveBeenCalled();
		expect(asked()).not.toContain('/downloads/d1/retry');
	});
});

describe('a sheet opened with no Site named', () => {
	it('asks which first, and takes nothing until one is chosen', async () => {
		await draw({ site: '' });
		expect(document.querySelector('textarea')).toBeNull();
		pressWithMouse(document.querySelector('[role="combobox"], [aria-haspopup="listbox"]'));
		await settle();
		const option = [...document.querySelectorAll<HTMLElement>('[role="option"]')];
		expect(option.map(words)).toEqual(['Marchfield', 'Tidewater']);
		option[1].dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
		option[1].click();
		await settle();
		expect(words(document.body)).toContain('Add cookies for Tidewater');
		expect(box()).not.toBeNull();
	});
});
