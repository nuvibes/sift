// SPDX-License-Identifier: AGPL-3.0-or-later
/* The fields that complete from the library, a date typed in segments, and a country chosen from
   the list: what each writes into the draft. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ suggestionsFor: vi.fn() }));
vi.mock('$lib/search/search.svelte', async (real) => ({
	...(await real<typeof import('$lib/search/search.svelte')>()),
	suggestionsFor: mocks.suggestionsFor
}));

import { words } from '$lib/design/testing.svelte';
import type { FieldDescription } from '$lib/entity/records.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { noServerAt, pressWithMouse } from '../../../test-setup';
import FieldEditor from './FieldEditor.svelte';

/* A pick is remembered on the account, which this file is not about. */
noServerAt('/api/settings/interface');

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function draw(
	field: Partial<FieldDescription>,
	value: unknown,
	more: { self?: string } = {}
): ReturnType<typeof vi.fn> {
	const onchange = vi.fn();
	drawn = mount(FieldEditor, {
		target: host,
		props: {
			field: {
				key: 'x',
				subject: 'person',
				label: 'Field',
				kind: 'text',
				shown: 'record',
				group: 'record',
				editable: true,
				links_to: null,
				help: null,
				imported: false,
				suggests: null,
				entry: null,
				ordered: false,
				...field
			} as FieldDescription,
			value,
			onchange,
			id: 'the-box',
			...more
		}
	}) as Record<string, unknown>;
	flushSync();
	return onchange;
}

const box = () => host.querySelector<HTMLInputElement>('input#the-box')!;
const offered = () => [...document.querySelectorAll('[role="option"]')].map(words);

function type(text: string): void {
	box().value = text;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { configurable: true, value: () => false });
		}
	}
	mocks.suggestionsFor.mockResolvedValue([]);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	mocks.suggestionsFor.mockReset();
	vi.restoreAllMocks();
});

describe('a list that completes from the library', () => {
	const ARTISTS = { kind: 'names', suggests: 'artist', entry: 'another artist' } as const;

	it('asks for what to type, and gains what was typed on Enter', () => {
		const changed = draw(ARTISTS, ['Ada Byron']);
		expect(box().placeholder).toBe('another artist');
		type(' Caius Delamere ');
		expect(changed).not.toHaveBeenCalled();
		const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
		box().dispatchEvent(enter);
		flushSync();
		expect(enter.defaultPrevented).toBe(true);
		expect(changed).toHaveBeenCalledExactlyOnceWith(['Ada Byron', 'Caius Delamere']);
		expect(box().value).toBe('');
	});

	it('gains what was typed on Add', () => {
		const changed = draw(ARTISTS, []);
		type('Cassia Lynn');
		[...host.querySelectorAll('button')].find((one) => words(one) === 'Add')!.click();
		expect(changed).toHaveBeenCalledExactlyOnceWith(['Cassia Lynn']);
	});

	it('offers the names the library knows for that field', async () => {
		mocks.suggestionsFor.mockResolvedValue([{ value: 'Cassia Lynn' }]);
		draw(ARTISTS, []);
		type('cas');
		await vi.waitFor(() => {
			flushSync();
			expect(offered()).toEqual(['Cassia Lynn']);
		});
		expect(mocks.suggestionsFor).toHaveBeenCalledExactlyOnceWith('artist', 'cas');
	});
});

describe('one value that completes from the library', () => {
	it('is written as it is typed, a name nobody has heard of included', () => {
		const changed = draw({ suggests: 'site' }, 'Northlight');
		expect(box().value).toBe('Northlight');
		type('Northlight Media');
		expect(changed).toHaveBeenCalledExactlyOnceWith('Northlight Media');
	});

	it('is never offered the name of the record being edited', async () => {
		mocks.suggestionsFor.mockResolvedValue([
			{ value: 'Northlight Media' },
			{ value: 'Northlight Raw' }
		]);
		draw({ suggests: 'site' }, '', { self: 'Northlight Media' });
		type('north');
		await vi.waitFor(() => {
			flushSync();
			expect(offered()).toEqual(['Northlight Raw']);
		});
	});
});

describe('a date', () => {
	const part = (name: string) => host.querySelector<HTMLElement>(`[data-segment="${name}"]`)!;

	it('is drawn from the day the record holds, under the name of its field', () => {
		draw({ kind: 'date', label: 'Birthdate' }, '1990-04-09');
		expect(host.querySelector('[role="group"]')?.getAttribute('aria-label')).toBe('Birthdate');
		expect(['year', 'month', 'day'].map((one) => Number(words(part(one))))).toEqual([1990, 4, 9]);
		expect(part('day').id).toBe('the-box');
	});

	it('is written back as a plain day when a segment moves', () => {
		const changed = draw({ kind: 'date' }, '1990-04-09');
		part('day').focus();
		part('day').dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true })
		);
		flushSync();
		expect(changed).toHaveBeenLastCalledWith('1990-04-10');
	});
});

describe('a country', () => {
	async function choose(label: string): Promise<void> {
		pressWithMouse(host.querySelector<HTMLElement>('.ui-select')!);
		flushSync();
		const option = await vi.waitFor(() => {
			flushSync();
			const found = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
				(one) => words(one) === label
			);
			if (!found) throw new Error(`no ${label} in the list`);
			return found;
		});
		pressWithMouse(option);
		flushSync();
	}

	it('reads as its name and is written as its code', async () => {
		const changed = draw({ kind: 'country' }, 'NO');
		expect(words(host.querySelector('.ui-select'))).toContain('Norway');
		await choose('Denmark');
		expect(changed).toHaveBeenCalledExactlyOnceWith('DK');
	});

	it('is cleared by Not set', async () => {
		const changed = draw({ kind: 'country' }, 'NO');
		await choose('Not set');
		expect(changed).toHaveBeenCalledExactlyOnceWith('');
	});
});

it('makes a tag nobody has yet and puts it in the draft beside the ones held', async () => {
	vi.spyOn(tags, 'choices').mockResolvedValue({ items: [], total: 0 } as never);
	const create = vi.spyOn(tags, 'create').mockResolvedValue({ id: 't3', name: 'dusk' } as never);
	const changed = draw({ kind: 'tags', label: 'Tags' }, [{ id: 't1', name: 'pier' }]);
	[...host.querySelectorAll('button')]
		.find((one) => words(one) === 'Tag')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	const filter = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLInputElement>('.ui-menu input');
		if (!found) throw new Error('no box to type a tag in');
		return found;
	});
	filter.value = 'dusk';
	filter.dispatchEvent(new Event('input', { bubbles: true }));
	const row = await vi.waitFor(() => {
		flushSync();
		const found = [...document.querySelectorAll<HTMLElement>('.ui-menu *')].find(
			(one) => one.classList.contains('name') && words(one) === 'Create dusk'
		);
		if (!found) throw new Error('nothing offers to create it');
		return found;
	});
	row.click();
	await vi.waitFor(() =>
		expect(changed).toHaveBeenCalledExactlyOnceWith([
			{ id: 't1', name: 'pier' },
			{ id: 't3', name: 'dusk' }
		])
	);
	expect(create).toHaveBeenCalledExactlyOnceWith('dusk');
});
