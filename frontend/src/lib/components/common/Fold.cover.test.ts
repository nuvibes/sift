import { afterEach, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import Fold from './Fold.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

it('draws the count after the words of a section, inside the one press, open or shut', () => {
	drawn = mount(Fold, {
		target: document.body,
		props: {
			section: true,
			summary: 'Alike',
			tail: '12',
			children: createRawSnippet(() => ({ render: () => '<p class="held">inside</p>' }))
		}
	}) as Record<string, unknown>;
	flushSync();
	const press = document.querySelector<HTMLButtonElement>('h3 button[aria-expanded]')!;
	expect(press.querySelector('.tail')?.textContent).toBe('12');
	expect(press.textContent).toMatch(/Alike\s*12/);

	press.click();
	flushSync();

	expect(press.getAttribute('aria-expanded')).toBe('false');
	expect(press.querySelector('.tail')?.textContent).toBe('12');
});
