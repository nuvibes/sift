// SPDX-License-Identifier: AGPL-3.0-or-later
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it } from 'vitest';

import NamedFew from './NamedFew.svelte';

let shown: ReturnType<typeof mount> | null = null;
afterEach(() => {
	if (shown) void unmount(shown);
	document.body.replaceChildren();
});

it('names the first few and the rest a press away, with no link out of the question', () => {
	const names = Array.from({ length: 7 }, (_, at) => `clip ${at}.mp4`);
	shown = mount(NamedFew, { target: document.body, props: { names, noun: 'files' } });
	flushSync();
	const listed = () => [...document.querySelectorAll('li')].map((one) => one.textContent?.trim());

	expect(listed()).toEqual(names.slice(0, 5));
	document.querySelector('button')?.click();
	flushSync();
	expect(listed()).toEqual(names);
	expect(document.querySelector('a')).toBeNull();
});
