/* What a Saved Layout's preview says its cells play, inside the bubble that draws it. */
import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { words } from '$lib/design/testing.svelte';
import LayoutSnapshot from './LayoutSnapshot.svelte';
import source from './LayoutSnapshot.svelte?raw';

const LONG = [
	'Harbor walks and the long pier at the end of summer',
	'Rooftop evenings with the whole band and their friends',
	'Studio rehearsals before the first night of the autumn run'
];

let running: Record<string, unknown> | undefined;

afterEach(() => {
	if (running) void unmount(running);
	running = undefined;
	removeStyles();
	document.body.innerHTML = '';
});

function draw(text: string): HTMLElement {
	const cell = { source: text, media_kind: 'video_gif', sort: null, aspect: 'dynamic' };
	running = mount(LayoutSnapshot, {
		target: document.body,
		props: { wall: { layout: 'single', shape: null, cells: [cell as never] } }
	});
	flushSync();
	return document.querySelector<HTMLElement>('.snapshot')!;
}

it('draws a chip for each folder a cell filters on, so the chips wrap', () => {
	const snapshot = draw(`-in:${LONG.map((one) => `"${one}"`).join('|')}`);

	const chips = [...snapshot.querySelectorAll('.chip')];
	expect(chips, 'several folders ran on in one chip').toHaveLength(LONG.length);
	chips.forEach((chip, at) => expect(words(chip)).toContain(LONG[at]));
});

it('is never wider than the bubble, and wraps one long name whole', () => {
	const snapshot = draw(`in:"${LONG[0]}"`);
	applyStyles(source, snapshot);

	const box = getComputedStyle(snapshot);
	expect(box.getPropertyValue('min-inline-size')).toBe('0px');
	expect(box.getPropertyValue('max-inline-size')).toBe('100%');
	const label = getComputedStyle(snapshot.querySelector('.chip .label')!);
	expect(label.whiteSpace).toBe('normal');
});
