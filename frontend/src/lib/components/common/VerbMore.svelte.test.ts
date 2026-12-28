/*
 * The door at the end of a selection bar is named for what it acts on, counted the way the bar
 * counts: never "More for this person" with two picked.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { phoneWidth } from './phone-width.svelte';
import VerbMore from './VerbMore.svelte';
import type { Verb } from './verbs';

let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

const verbs: Verb[] = [{ id: 'hide', label: 'Hide', icon: 'visibility_off', run: () => {} }];

function labelFor(ids: string[], noun: string, plural?: string): string | null {
	const host = document.createElement('div');
	document.body.append(host);
	instance = mount(VerbMore, { target: host, props: { verbs, ids, noun, plural } });
	flushSync();
	return host.querySelector('button')?.getAttribute('aria-label') ?? null;
}

describe('the More door on a selection bar', () => {
	it('names the one thing when one is picked', () => {
		expect(labelFor(['a'], 'person', 'people')).toBe('More for this person');
	});

	it('counts what is picked when there are several, in the bar\u2019s own plural', () => {
		expect(labelFor(['a', 'b'], 'person', 'people')).toBe('More for 2 people');
	});

	it('adds an s where no plural is given', () => {
		expect(labelFor(['a', 'b', 'c'], 'file')).toBe('More for 3 files');
	});
});

describe('the door the bar joins to it', () => {
	it('draws Add to and the dots as one control, the dots still named for the picks', () => {
		const host = document.createElement('div');
		document.body.append(host);
		const door: Verb = {
			id: 'add',
			label: 'Add to',
			icon: 'add',
			leads: true,
			children: [{ id: 'tag', label: 'Tag', icon: 'shoppingmode', run: () => {} }]
		};
		instance = mount(VerbMore, {
			target: host,
			props: { verbs, ids: ['a', 'b'], noun: 'file', door }
		});
		flushSync();
		const presses = [...host.querySelectorAll('button')];
		expect(presses).toHaveLength(2);
		expect(presses[0].textContent).toContain('Add to');
		expect(presses[1].getAttribute('aria-label')).toBe('More for 2 files');
		const one = host.querySelector('[role="group"]');
		expect(one?.contains(presses[0]) && one.contains(presses[1])).toBe(true);
	});
});

describe("the door on a phone's bar", () => {
	function bar(given: Verb[]): HTMLButtonElement[] {
		phoneWidth.yes = true;
		const host = document.body.appendChild(document.createElement('div'));
		instance = mount(VerbMore, { target: host, props: { verbs: given, ids: ['a'], noun: 'file' } });
		flushSync();
		return [...host.querySelectorAll('button')];
	}

	it('is the verb itself where it would hold one', () => {
		const run = vi.fn();
		const [press] = bar([{ ...verbs[0], run }]);
		expect(press.textContent).toContain('Hide');
		press.click();
		expect(run).toHaveBeenCalledExactlyOnceWith(['a']);
	});

	it('is More where it holds several, or one that holds its own', () => {
		const names = (given: Verb[]) => bar(given).map((one) => one.getAttribute('aria-label'));
		expect(names([...verbs, { ...verbs[0], id: 'share' }])).toEqual(['More for this file']);
		unmount(instance!);
		document.body.innerHTML = '';
		expect(names([{ id: 'add', label: 'Add to', icon: 'add', children: verbs }])).toEqual([
			'More for this file'
		]);
	});
});
