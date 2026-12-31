// SPDX-License-Identifier: AGPL-3.0-or-later
/* The long half of a record, what a save sends of a list, and one field alone kept or left by key. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';

import type { FieldDescription } from '$lib/entity/records.svelte';

const mocks = vi.hoisted(() => ({ all: [] as FieldDescription[] }));
vi.mock('$lib/entity/records.svelte', async (real) => {
	const actual = await real<typeof import('$lib/entity/records.svelte')>();
	class Standing extends actual.Fields {
		override of(): FieldDescription[] {
			return mocks.all;
		}
	}
	return { ...actual, fields: new Standing() };
});

import { words } from '$lib/design/testing.svelte';
import { SaveRefused } from '$lib/entity/records.svelte';
import RecordGrid from './RecordGrid.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function field(key: string, label: string, kind = 'text'): FieldDescription {
	return {
		key,
		subject: 'asset',
		label,
		kind,
		shown: 'record',
		group: 'record',
		editable: true,
		links_to: null,
		help: null,
		imported: false,
		suggests: null,
		entry: null,
		ordered: false
	} as FieldDescription;
}

function draw(
	values: Record<string, unknown>,
	more: Partial<ComponentProps<typeof RecordGrid>> = {}
): void {
	drawn = mount(RecordGrid, {
		target: host,
		props: { subject: 'asset', values, label: 'File Info', ...more }
	}) as Record<string, unknown>;
	flushSync();
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

const named = (label: string) => host.querySelector<HTMLElement>(`[aria-label="${label}"]`);
const rows = (list: string) => [...host.querySelectorAll(`${list} dt`)].map(words);

function type(box: HTMLInputElement | HTMLTextAreaElement, text: string): void {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function press(box: HTMLElement, key: string): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true });
	box.dispatchEvent(event);
	flushSync();
	return event;
}

beforeEach(() => {
	mocks.all = [];
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

describe('the long fields', () => {
	beforeEach(() => {
		mocks.all = [
			field('about', 'About', 'paragraph'),
			field('names', 'Other names', 'names'),
			field('title', 'Title')
		];
	});

	it('stand after the short ones, a paragraph last of all', () => {
		draw({ about: 'Two lines', names: ['Odo'], title: 'Dune' });
		expect(rows('.record')).toEqual(['Title']);
		expect(rows('.wide')).toEqual(['Other names', 'About']);
	});

	it('are labelled by name only while they are boxes', () => {
		draw({ about: 'Two lines', names: [], title: 'Dune' }, { editing: true });
		const label = host.querySelector<HTMLLabelElement>('.wide .fact:last-child label')!;
		expect(label.control).toBe(host.querySelector('textarea'));
		expect(host.querySelector('textarea')?.value).toBe('Two lines');
	});

	it("carry the caller's line under them while read", () => {
		const under = createRawSnippet<[FieldDescription]>((one) => ({
			render: () => `<i class="under">from ${one().label}</i>`
		}));
		draw({ about: 'Two lines', names: ['Odo'], title: 'Dune' }, { under });
		expect([...host.querySelectorAll('.wide .under')].map(words)).toEqual([
			'from Other names',
			'from About'
		]);
	});
});

it('saves a list trimmed and without its blank entries, and everything else as typed', async () => {
	mocks.all = [
		field('title', 'Title'),
		field('names', 'Other names', 'names'),
		field('links', 'Links', 'links'),
		field('extra', 'Extra names', 'names')
	];
	const onsave = vi.fn(async () => undefined);
	draw({ title: ' Dune ', names: ['Odo', 'Ilsa'], links: null }, { editing: true, onsave });
	type(host.querySelector<HTMLInputElement>('[aria-label="Other names, 1"]')!, '  ');
	type(host.querySelector<HTMLInputElement>('[aria-label="Other names, 2"]')!, ' Ilsa Marrow ');
	host
		.querySelector('form')!
		.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	await settle();
	expect(onsave).toHaveBeenCalledExactlyOnceWith({
		title: ' Dune ',
		names: ['Ilsa Marrow'],
		links: []
	});
});

describe('one field alone', () => {
	const onsave = vi.fn<(draft: Record<string, unknown>) => Promise<void>>();

	async function add(kind = 'text'): Promise<HTMLInputElement | HTMLTextAreaElement> {
		mocks.all = [field('music', 'Music', kind)];
		draw({ music: null }, { onadd: () => undefined, onsave });
		named('Add Music')!.click();
		await settle();
		return host.querySelector<HTMLInputElement | HTMLTextAreaElement>(
			'.edit-marks input, .edit-marks textarea'
		)!;
	}

	beforeEach(() => {
		onsave.mockReset();
		onsave.mockResolvedValue(undefined);
	});

	it('is kept by Enter', async () => {
		const box = await add();
		type(box, 'A tune');
		expect(press(box, 'Enter').defaultPrevented).toBe(true);
		await settle();
		expect(onsave).toHaveBeenCalledExactlyOnceWith({ music: 'A tune' });
		expect(host.querySelector('.edit-marks')).toBeNull();
	});

	it('is left by Escape, which goes no further and saves nothing', async () => {
		const beyond = vi.fn();
		document.body.addEventListener('keydown', beyond);
		const box = await add();
		type(box, 'A tune');
		const event = press(box, 'Escape');
		document.body.removeEventListener('keydown', beyond);
		expect(event.defaultPrevented).toBe(true);
		expect(beyond).not.toHaveBeenCalled();
		expect(host.querySelector('.edit-marks')).toBeNull();
		expect(named('Add Music')).not.toBeNull();
		expect(onsave).not.toHaveBeenCalled();
	});

	it('keeps Enter for a new line where it is a paragraph', async () => {
		const box = await add('paragraph');
		type(box, 'A line');
		expect(press(box, 'Enter').defaultPrevented).toBe(false);
		await settle();
		expect(onsave).not.toHaveBeenCalled();
		expect(host.querySelector('.edit-marks')).not.toBeNull();
	});

	for (const [failure, said] of [
		[new SaveRefused('That name is taken.'), 'That name is taken.'],
		[new Error('down'), "Sift couldn't save your changes."]
	] as const) {
		it(`stays open with what was typed, saying "${said}"`, async () => {
			onsave.mockRejectedValue(failure);
			const box = await add();
			type(box, 'A tune');
			named('Save Music')!.click();
			await settle();
			expect(words(host)).toContain(said);
			expect(host.querySelector<HTMLInputElement>('.edit-marks input')?.value).toBe('A tune');
			named('Keep what was in Music')!.click();
			flushSync();
			expect(words(host)).not.toContain(said);
		});
	}
});
