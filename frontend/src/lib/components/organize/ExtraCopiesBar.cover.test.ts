/* The copies the last task left where they were, and what the chooser says when the server does
 * not go along with it. */
import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import ExtraCopiesBar from './ExtraCopiesBar.svelte';

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');

const left = (from: number, to: number) =>
	Array.from({ length: to - from }, (_, at) => ({
		asset_id: `a${from + at}`,
		location_id: `l${from + at}`,
		path: `D:/shelf/wrenfield_${from + at}.mp4`,
		reason: 'read_only'
	}));

const viewOf = (more: Record<string, unknown> = {}) => ({
	mode: 'sift',
	choices: [
		{ key: 'off', label: 'Off' },
		{ key: 'sift', label: 'Remove from Sift' },
		{ key: 'disk', label: 'Delete from disk' }
	],
	last: null,
	left: [],
	left_total: 0,
	...more
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	get.mockReset().mockResolvedValue(viewOf());
	post.mockReset().mockResolvedValue({});
	/* jsdom has no pointer capture, and the primitive releases it on the way down. */
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, {
				value: () => false,
				writable: true,
				configurable: true
			});
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await Promise.resolve();
	flushSync();
}

async function show(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(ExtraCopiesBar, { target: host }) as Record<string, unknown>;
	flushSync();
	await settle();
}

async function pick(label: string): Promise<void> {
	pressWithMouse(host.querySelector('.ui-select'));
	flushSync();
	const row = [...document.querySelectorAll('.ui-select-item')].find(
		(one) => one.textContent?.trim() === label
	);
	if (!row) throw new Error(`no choice called ${label}`);
	pressWithMouse(row);
	await settle();
}

const chosen = () => host.querySelector('.ui-select-value')?.textContent?.trim();
const rows = () => [...host.querySelectorAll('.left li')];

async function press(label: string): Promise<void> {
	const found = [...host.querySelectorAll('button')].find((one) => words(one) === label);
	if (!found) throw new Error(`no button called ${label}`);
	found.click();
	await settle();
}

describe('what the last task did', () => {
	const last = {
		ended_at: 1,
		files: 2,
		freed_bytes: 0,
		left: [{ reason: 'read_only', count: 1 }],
		mode: 'sift',
		removed: 3
	};

	it('is said under the setting, and read again when the library changes', async () => {
		await show();
		expect(host.querySelector('.last')).toBeNull();

		get.mockResolvedValue(viewOf({ last }));
		libraryChanges.changed();
		flushSync();
		await settle();
		expect(host.querySelector('.last')?.textContent).toBe(
			"The last task removed 3 copies of 2 files from Sift, and 1 copy stayed: 1 in a folder Sift can't change."
		);
	});

	it('lists each copy that stayed by where it is and why', async () => {
		const [one, other] = left(0, 2);
		get.mockResolvedValue(
			viewOf({ left: [one, { ...other, path: null, reason: 'in_use' }], left_total: 2 })
		);
		await show();
		expect(rows()).toHaveLength(2);
		expect(rows()[0].textContent).toContain('wrenfield_0.mp4');
		expect(rows()[0].querySelector('.why')?.textContent).toBe("in a folder Sift can't change");
		expect(rows()[1].textContent).toContain('A library folder you removed');
		expect(rows()[1].querySelector('.why')?.textContent).toBe('open in another program');
	});

	it('shows a few, and reads the rest from the server as they are asked for', async () => {
		get.mockResolvedValue(viewOf({ left: left(0, 4), left_total: 7 }));
		await show();
		const first = rows().length;
		expect(first).toBeLessThan(7);
		expect(host.querySelector('.show-more .count')?.textContent?.trim()).toBe(
			`${first} of 7 copies that stayed`
		);

		get.mockClear();
		get.mockResolvedValue(viewOf({ left: left(0, 7), left_total: 7 }));
		await press(`Show ${7 - first} more`);
		expect(get).toHaveBeenCalledExactlyOnceWith('/reclaim/automatic', {
			query: { offset: 0, limit: 20 }
		});
		expect(rows()).toHaveLength(7);

		libraryChanges.changed();
		flushSync();
		await settle();
		expect(rows(), 'the list shut when the library changed').toHaveLength(7);
		expect(rows()[6].textContent).toContain('wrenfield_6.mp4');
	});
});

describe('turning it on', () => {
	it('asks nothing and goes back to what is saved when the copies cannot be counted', async () => {
		await show();
		get.mockRejectedValue(new Error('no answer'));
		await pick('Delete from disk');

		expect(document.querySelector('[role="alertdialog"], [role="dialog"]')).toBeNull();
		expect(post).not.toHaveBeenCalled();
		expect(chosen()).toContain('Remove from Sift');
		expect(host.textContent).toContain("Sift couldn't count the extra copies.");
	});
});
