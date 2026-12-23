/* The rows an answer would have to invent: nothing ticked to begin with, and each taken or left
 * alone, a kind at a time, or all together. */
import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { Missing } from '$lib/entity/tagger.svelte';
import CreatesList from './CreatesList.svelte';

const NAMES: Missing[] = [
	{ kind: 'person', name: 'quillmoss' },
	{ kind: 'person', name: 'beach' },
	{ kind: 'tag', name: 'beach' },
	{ kind: 'site', name: 'Quillhouse' },
	{ kind: 'song', name: 'the tide song' }
];

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

function draw(names = NAMES, already: Missing[] = []) {
	const props = reactiveProps<{ names: Missing[]; chosen: Missing[] }>({
		names,
		chosen: already
	});
	drawn = mount(CreatesList, {
		target: document.body.appendChild(document.createElement('div')),
		props
	}) as Record<string, unknown>;
	flushSync();
	return () => props.chosen.map((one) => `${one.kind} ${one.name}`);
}

const group = (label: string) =>
	[...document.querySelectorAll<HTMLElement>('.group')].find(
		(one) => words(one.querySelector('.heading > span:not(.icon)')) === label
	)!;

function press(label: string, within: ParentNode = document) {
	const button = [...within.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	);
	if (!button) throw new Error(`no button reading ${label}`);
	button.click();
	flushSync();
}

const tally = () => words(document.querySelector('.tally'));
const greyed = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('.both button')].find(
		(one) => words(one) === label
	)!.disabled;

it('lists every row under its kind, a kind it has no word for among them, with none ticked', () => {
	const chosen = draw();

	expect([...document.querySelectorAll('.group')].map(words)).toEqual([
		'People 2 Select all quillmoss beach',
		'Tags 1 Select all beach',
		'Sites 1 Select all Quillhouse',
		'Other 1 Select all the tide song'
	]);
	expect(words(document.querySelector('.lede'))).toContain("name 5 entries your library doesn't");
	expect(tally()).toBe('0 of 5 would be created');
	expect(chosen()).toEqual([]);
});

it('starts from nothing ticked where it is handed no choice to keep', () => {
	drawn = mount(CreatesList, { target: document.body, props: { names: NAMES } }) as Record<
		string,
		unknown
	>;
	flushSync();
	expect(tally()).toBe('0 of 5 would be created');

	press('Create quillmoss');

	expect(tally()).toBe('1 of 5 would be created');
});

describe('one row', () => {
	it('is taken by a press and left by the next, apart from a row of another kind spelled the same', () => {
		const chosen = draw();

		press('Create beach', group('Tags'));
		expect(chosen()).toEqual(['tag beach']);
		expect(tally()).toBe('1 of 5 would be created');

		press('Create beach', group('People'));
		press("Don't create beach", group('Tags'));

		expect(chosen()).toEqual(['person beach']);
		expect(
			group('Tags').querySelector('[aria-label="Create beach"]')?.getAttribute('aria-pressed')
		).toBe('false');
	});
});

describe('one kind', () => {
	it('is taken whole, once each, and left whole, the other kinds as they were', () => {
		const chosen = draw(NAMES, [NAMES[3], NAMES[0]]);

		press('Select all', group('People'));
		expect(chosen()).toEqual(['site Quillhouse', 'person quillmoss', 'person beach']);

		press('Clear', group('People'));
		expect(chosen()).toEqual(['site Quillhouse']);
	});
});

describe('all of them', () => {
	const all = () => document.querySelector('.both')!;

	it('are taken by one press and left by another, each greyed once it would do nothing', () => {
		const chosen = draw();
		expect([greyed('Select all'), greyed('Clear')]).toEqual([false, true]);

		press('Select all', all());
		expect(chosen()).toHaveLength(5);
		expect([greyed('Select all'), greyed('Clear')]).toEqual([true, false]);

		press('Clear', all());
		expect(chosen()).toEqual([]);
		expect(tally()).toBe('0 of 5 would be created');
	});
});
