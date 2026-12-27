/* The picking sheet from the keyboard, and what it does when the files' marks cannot be read. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { noServerAt } from '../../../test-setup';
import { reactiveProps } from '$lib/design/testing.svelte';
import PickDialog, { type Choice } from './PickDialog.svelte';
import type { OnAlready, PickChoice } from './verbs';
import type { FrequentKind } from '$lib/search/frequent.svelte';

const CHOICES: PickChoice[] = [
	{ id: 'a', name: 'marram' },
	{ id: 'b', name: 'sea holly' },
	{ id: 'c', name: 'marsh marram' }
];

interface Given {
	open: boolean;
	title: string;
	subject: string;
	choices: PickChoice[];
	createLabel?: string;
	maxlength?: number;
	none?: string;
	kind?: FrequentKind;
	confirmLabel: (on: number, off: number) => string;
	onpick: (choices: Choice[]) => void;
	oncreate?: (name: string) => Promise<Choice | null>;
	onsearch?: (typed: string) => Promise<PickChoice[]>;
	already?: () => Promise<Record<string, OnAlready>>;
	onunpick?: (choices: Choice[]) => void;
}

noServerAt('/api/settings/interface');

const onpick = vi.fn<(choices: Choice[]) => void>();
const oncreate = vi.fn<(name: string) => Promise<Choice | null>>();
let drawn: Record<string, unknown> | null = null;
let props: Given;

beforeEach(() => {
	vi.useFakeTimers();
	onpick.mockReset();
	oncreate.mockReset().mockResolvedValue(null);
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function show(more: Partial<Given> = {}): void {
	props = reactiveProps<Given>({
		open: true,
		title: 'Tag 2 files',
		subject: 'They keep the tags they have.',
		choices: CHOICES,
		confirmLabel: (on, off) => `${on} on, ${off} off`,
		onpick,
		...more
	});
	drawn = mount(PickDialog, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
}

async function pass(ms: number): Promise<void> {
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

const box = () => document.querySelector<HTMLInputElement>('.pick-sheet input')!;
const confirm = () => document.querySelector<HTMLButtonElement>('.confirm')!;
const ticked = () =>
	[...document.querySelectorAll('.rows button.ticked .name')].map((one) => one.textContent);

function type(words: string): void {
	box().value = words;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function key(name: string): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
	box().dispatchEvent(event);
	flushSync();
	return event;
}

describe('Enter in the box', () => {
	it('ticks the row that was named, empties the box and leaves the sheet up for the next', () => {
		show();
		type('sea holly');
		expect(key('Enter').defaultPrevented).toBe(true);
		expect(ticked()).toEqual(['sea holly']);
		expect(box().value).toBe('');
		expect(props.open).toBe(true);
		expect(onpick).not.toHaveBeenCalled();
		expect(confirm().textContent?.trim()).toBe('1 on, 0 off');
	});

	it('makes the one typed where nothing has that name, and finishes with it', async () => {
		oncreate.mockResolvedValue({ id: 'n', name: 'thrift' });
		show({ createLabel: 'Create', oncreate });
		type(' thrift ');
		key('Enter');
		await pass(0);
		expect(oncreate).toHaveBeenCalledExactlyOnceWith('thrift');
		expect(onpick).toHaveBeenCalledExactlyOnceWith([{ id: 'n', name: 'thrift' }]);
		expect(props.open).toBe(false);
	});

	it('stops a new tag at the 64 characters its name can hold', () => {
		show({ createLabel: 'Create', oncreate, kind: 'tag' });
		expect(box().maxLength).toBe(64);
	});

	it('stops a new name at the length its caller holds it to', () => {
		show({ createLabel: 'Create', oncreate, maxlength: 60 });
		expect(box().maxLength).toBe(60);
	});

	it('makes nothing where making is not offered', async () => {
		show({ oncreate });
		type('thrift');
		key('Enter');
		await pass(0);
		expect(oncreate).not.toHaveBeenCalled();
		expect(ticked()).toEqual([]);
		expect(box().value).toBe('thrift');
	});

	it('is the only key that chooses', () => {
		show();
		type('sea holly');
		expect(key('a').defaultPrevented).toBe(false);
		expect(ticked()).toEqual([]);
		expect(box().value).toBe('sea holly');
	});
});

describe('a list with nothing in it', () => {
	it("says the caller's sentence, and gives way to the press that creates one", () => {
		show({ choices: [], none: 'No groups yet.', createLabel: 'Create', oncreate });
		const line = () => document.querySelector('.pick-sheet p.none')?.textContent;
		expect(line()).toBe('No groups yet.');
		type('thrift');
		expect(line()).toBeUndefined();
		expect(document.querySelector('.make')?.textContent?.trim()).toBe('Create "thrift"');
	});
});

describe('the marks for what the files are already on', () => {
	it('are none at all when they cannot be read, and a press still puts them on', async () => {
		const onunpick = vi.fn();
		show({ already: () => Promise.reject(new Error('no answer')), onunpick });
		await pass(0);
		const rows = [...document.querySelectorAll<HTMLButtonElement>('.rows button')];
		expect(rows.map((one) => one.getAttribute('aria-pressed'))).toEqual([
			'false',
			'false',
			'false'
		]);

		rows[0].click();
		flushSync();
		confirm().click();
		flushSync();
		expect(onpick).toHaveBeenCalledExactlyOnceWith([CHOICES[0]]);
		expect(onunpick).not.toHaveBeenCalled();
	});
});
