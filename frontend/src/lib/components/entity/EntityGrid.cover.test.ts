/* A wall inside a page about something: the band above its title, and none where it has none. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import EntityGrid from './EntityGrid.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const said = (text: string) => createRawSnippet(() => ({ render: () => `<p>${text}</p>` }));

function draw(over: object) {
	drawn = mount(EntityGrid, {
		target: document.body,
		props: {
			title: 'tags',
			icon: 'shoppingmode',
			empty: 'none yet',
			drawn: 1,
			children: said('a card'),
			...over
		}
	}) as Record<string, unknown>;
	flushSync();
	return document.body.textContent!;
}

it('draws the band before the title and the cards', () => {
	const text = draw({ above: said('about the beach') });

	const order = ['about the beach', 'tags', 'a card'].map((one) => text.indexOf(one));
	expect(order).not.toContain(-1);
	expect(order).toEqual([...order].sort((a, b) => a - b));
});

it('leaves the band to the frame it is drawn inside', () => {
	const text = draw({ above: said('about the beach'), inside: true });

	expect(text).toContain('a card');
	expect(text).not.toContain('about the beach');
});
