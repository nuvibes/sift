/*
 * The door at the end of a selection bar is named for what it acts on, counted the way the bar
 * counts: never "More for this person" with two picked.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it } from 'vitest';
import VerbMore from './VerbMore.svelte';
import type { Verb } from './verbs';

let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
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
