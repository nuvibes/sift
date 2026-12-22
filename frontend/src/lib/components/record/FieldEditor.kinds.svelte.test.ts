// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each kind of field writes into the draft: lists, addresses, a yes or no, a paragraph, a
 * height in feet and inches, and the tags. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { tags } from '$lib/entity/tags.svelte';
import type { FieldDescription } from '$lib/entity/records.svelte';
import { heightFromParts } from '$lib/shell/measure';
import { appearance } from '$lib/theme/appearance.svelte';
import { noServerAt } from '../../../test-setup';
import FieldEditor from './FieldEditor.svelte';

/* A pick is remembered on the account, which this file is not about. */
noServerAt('/api/settings/interface');

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function draw(kind: string, value: unknown, over: object = {}) {
	const onchange = vi.fn();
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(FieldEditor, {
		target: host,
		props: {
			field: {
				key: 'x',
				subject: 'person',
				label: 'Field',
				kind,
				editable: true,
				suggests: null,
				entry: 'another name',
				...over
			} as unknown as FieldDescription,
			value,
			onchange
		}
	});
	flushSync();
	return onchange;
}

function type(box: HTMLInputElement | HTMLTextAreaElement, text: string): void {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

const box = () => host.querySelector<HTMLInputElement>('input')!;
const add = () =>
	[...host.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === 'Add')!;

describe('a list', () => {
	it('gains what was typed, by Add or by Enter, which never submits the record', () => {
		const changed = draw('names', ['wren']);
		type(box(), '  Odo ');
		add().click();
		expect(changed).toHaveBeenLastCalledWith(['wren', 'Odo']);
		flushSync();
		expect(box().value).toBe('');

		type(box(), 'Ilsa');
		const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
		box().dispatchEvent(enter);
		expect(enter.defaultPrevented).toBe(true);
		expect(changed).toHaveBeenLastCalledWith(['wren', 'Ilsa']);
	});

	it('takes neither nothing nor what it already holds, whatever its capitals', () => {
		const changed = draw('names', ['wren']);
		type(box(), '   ');
		add().click();
		type(box(), 'wREN');
		add().click();
		expect(changed).not.toHaveBeenCalled();
	});

	it('is edited in place as it is typed, and an entry is taken out', () => {
		const changed = draw('names', ['wren', { alias: 'Odo' }]);
		type(host.querySelector<HTMLInputElement>('input[aria-label="Field, 2"]')!, 'Odo ');
		expect(changed).toHaveBeenLastCalledWith(['wren', 'Odo ']);
		host.querySelector<HTMLButtonElement>('button[aria-label="Remove wren"]')!.click();
		expect(changed).toHaveBeenLastCalledWith(['Odo']);
	});

	it('draws an address with the mark of its Site, and with a plain one where that is missing', () => {
		draw('links', [{ url: 'https://vimeo.com/x' }, { url: 'https://nowhere.test/x' }]);
		const rows = [...host.querySelectorAll('.entries li')];
		let mark = rows[0].querySelector('img.mark');
		for (let tries = 0; mark && tries < 6; tries += 1) {
			mark.dispatchEvent(new Event('error'));
			flushSync();
			mark = rows[0].querySelector('img.mark');
		}
		expect(mark).toBeNull();
		expect(rows[0].querySelector('.icon')).not.toBeNull();
	});
});

describe('one value', () => {
	it('is a real yes or no, however the record holds it', () => {
		const changed = draw('flag', '1');
		const toggle = host.querySelector<HTMLButtonElement>('[role="switch"]')!;
		expect(toggle.getAttribute('aria-checked')).toBe('true');
		toggle.click();
		expect(changed).toHaveBeenLastCalledWith(false);
	});

	it('is a paragraph, or a line, as it is typed', () => {
		const long = draw('paragraph', 'Before');
		type(host.querySelector('textarea')!, 'After');
		expect(long).toHaveBeenLastCalledWith('After');
		void unmount(drawn!);
		document.body.innerHTML = '';

		const line = draw('link', null);
		expect(box().getAttribute('inputmode')).toBe('url');
		type(box(), 'example.test');
		expect(line).toHaveBeenLastCalledWith('example.test');
	});
});

describe('a height in feet and inches', () => {
	const units = appearance.units;
	beforeEach(() => {
		vi.spyOn(appearance, 'units', 'get').mockReturnValue('imperial');
	});
	afterEach(() => expect(appearance.units).toBe(units));

	const typed = (at: number, value: string) => {
		const one = host.querySelectorAll<HTMLInputElement>('.parts input')[at];
		one.focus();
		type(one, value);
		one.dispatchEvent(new Event('change', { bubbles: true }));
		one.blur();
		flushSync();
	};

	it('is kept whole in centimeters whichever box is typed in, and cleared by zero in both', () => {
		const changed = draw('length', heightFromParts(5, 7));
		expect(
			[...host.querySelectorAll<HTMLInputElement>('.parts input')].map((one) => one.value)
		).toEqual(['5', '7']);
		typed(0, '6');
		expect(changed).toHaveBeenLastCalledWith(heightFromParts(6, 7));
		typed(1, '2');
		expect(changed).toHaveBeenLastCalledWith(heightFromParts(5, 2));
		void unmount(drawn!);
		document.body.innerHTML = '';

		const cleared = draw('length', heightFromParts(0, 7));
		typed(1, '0');
		expect(cleared).toHaveBeenLastCalledWith('');
	});
});

describe('the tags', () => {
	const HELD = [{ id: 't1', name: 'pier' }];

	beforeEach(() => {
		vi.spyOn(tags, 'choices').mockResolvedValue({
			items: [
				{ id: 't1', name: 'pier' },
				{ id: 't2', name: 'beach' }
			],
			total: 9
		} as never);
		vi.spyOn(tags, 'create').mockResolvedValue({ id: 't3', name: 'dusk' } as never);
	});

	async function settle() {
		for (let turn = 0; turn < 10; turn += 1) {
			flushSync();
			await Promise.resolve();
		}
		flushSync();
	}

	async function open() {
		[...host.querySelectorAll<HTMLButtonElement>('button')]
			.find((one) => words(one).startsWith('Tag'))!
			.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await settle();
	}

	const row = (name: string) =>
		[...document.querySelectorAll<HTMLElement>('.ui-menu button, .ui-menu [role="menuitem"]')].find(
			(one) => words(one).includes(name)
		);

	it('are offered less the ones it holds, and one picked joins the draft', async () => {
		const changed = draw('tags', HELD);
		await open();
		await vi.waitFor(() => expect(row('beach')).toBeDefined());
		expect(row('pier')).toBeUndefined();
		row('beach')!.click();
		await settle();
		expect(changed).toHaveBeenLastCalledWith([...HELD, { id: 't2', name: 'beach' }]);
	});

	it('are taken off one at a time', () => {
		const changed = draw('tags', HELD);
		host.querySelector<HTMLButtonElement>('button[aria-label*="pier"]')!.click();
		expect(changed).toHaveBeenLastCalledWith([]);
	});
});
