import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import SplitButton from './SplitButton.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

it('refuses a main half that opens a menu with no name for it', () => {
	const draw = (leadMenuLabel?: string) => {
		drawn = mount(SplitButton, {
			target: document.body,
			props: {
				trailingLabel: 'More',
				ontrailing: vi.fn(),
				leadMenu: createRawSnippet(() => ({ render: () => '<p>rows</p>' })),
				leadMenuLabel
			}
		}) as Record<string, unknown>;
		flushSync();
	};

	expect(() => draw()).toThrow('A main half that opens a menu has to name it');
	expect(() => draw('Add to')).not.toThrow();
});
