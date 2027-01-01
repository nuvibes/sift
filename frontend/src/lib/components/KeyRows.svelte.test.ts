import { afterEach, beforeEach, expect, it } from 'vitest';
import { flushSync, mount } from 'svelte';
import KeyRows from './KeyRows.svelte';
import type { Shortcut } from '$lib/shell/shortcuts';

let host: HTMLDivElement;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => host.remove());

function shortcut(id: string, shown: string, does: string): Shortcut {
	return { id, keys: [shown], shown, does, area: 'Anywhere' } as unknown as Shortcut;
}

function draw(shortcuts: readonly Shortcut[]) {
	mount(KeyRows, { target: host, props: { shortcuts } });
	flushSync();
}

it('draws the key and what it does as one pair, in that order', () => {
	draw([shortcut('app.search', 'Ctrl + F', 'Search your library')]);

	expect(host.querySelectorAll('dt')).toHaveLength(1);
	expect(host.querySelector('dt')?.textContent).toBe('Ctrl + F');
	expect(host.querySelector('dd')?.textContent).toBe('Search your library');
});

it('keeps the order it was handed rather than sorting', () => {
	draw([
		shortcut('one', '1', 'The first thing'),
		shortcut('two', '2', 'The second thing'),
		shortcut('three', '3', 'The third thing')
	]);

	expect([...host.querySelectorAll('dt')].map((each) => each.textContent)).toEqual(['1', '2', '3']);
	expect([...host.querySelectorAll('dd')].map((each) => each.textContent)).toEqual([
		'The first thing',
		'The second thing',
		'The third thing'
	]);
});

it('draws an empty list as an empty list rather than as nothing at all', () => {
	draw([]);

	expect(host.querySelector('dl')).not.toBeNull();
	expect(host.querySelectorAll('dt')).toHaveLength(0);
});
