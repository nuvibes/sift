import { afterEach, beforeEach, expect, it } from 'vitest';
import { flushSync, mount } from 'svelte';
import Shortcuts from './Shortcuts.svelte';
import { SHORTCUTS, shortcutsByArea } from '$lib/shell/shortcuts';

let host: HTMLDivElement;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	mount(Shortcuts, { target: host });
	flushSync();
});

afterEach(() => host.remove());

function headings(): string[] {
	return [...host.querySelectorAll('h2')].map((each) => each.textContent ?? '');
}

it('heads one group per area that has a key in it, in the declared order', () => {
	const expected = shortcutsByArea().map((group) => group.area);

	expect(headings()).toEqual(expected);
	expect(expected.length).toBeGreaterThan(0);
});

it('draws a heading for each group it is given, and does no filtering of its own', () => {
	expect(headings()).toHaveLength(shortcutsByArea().length);
	expect(host.querySelectorAll('dl')).toHaveLength(shortcutsByArea().length);
});

it('draws every declared shortcut exactly once, key and sentence together', () => {
	const keys = [...host.querySelectorAll('dt')].map((each) => {
		const copy = each.cloneNode(true) as Element;
		copy.querySelector('.sizer')?.remove();
		return copy.textContent?.trim();
	});
	const sentences = [...host.querySelectorAll('dd')].map((each) => each.textContent);

	expect(keys).toHaveLength(SHORTCUTS.length);
	for (const one of SHORTCUTS) {
		expect(keys).toContain(one.shown);
		expect(sentences).toContain(one.does);
	}
});

it('says what the section is and that a key only answers where it belongs', () => {
	expect(host.querySelector('h1')).toBeNull();
	expect(host.querySelector('[id="shortcuts.keys"]')?.textContent).toContain(
		"Shortcuts only work on the page they're for, and not while you're typing"
	);
});
