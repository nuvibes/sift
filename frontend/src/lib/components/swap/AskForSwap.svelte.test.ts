// SPDX-License-Identifier: AGPL-3.0-or-later
/* The question before a guest's request: one file by its name, and which files a count stands for. */
import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { swapAsk } from '$lib/swap/ask.svelte';
import AskForSwap from './AskForSwap.svelte';

let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	swapAsk.open = false;
	flushSync();
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.replaceChildren();
});

function ask(names: Record<string, string | null>): string {
	drawn = mount(AskForSwap, { target: document.body });
	swapAsk.files(Object.keys(names), (id) => names[id]);
	flushSync();
	return document.body.textContent?.replace(/\s+/g, ' ') ?? '';
}

it('asks for one file by its name, with no list', () => {
	const said = ask({ a: 'harbor-walk.mp4' });
	expect(said).toContain('Ask for the file "harbor-walk.mp4" in a swap?');
	expect(said).not.toContain('Show which');
});

it('counts several and lists each, one with no name to show as a file', () => {
	const said = ask({ a: 'harbor-walk.mp4', b: null, c: 'late-ferry.mp4' });
	expect(said).toContain('Ask for 3 files in a swap?');
	expect(said).toContain('Show which');
	const rows = [...document.querySelectorAll('details li')].map((one) => one.textContent);
	expect(rows).toEqual(['harbor-walk.mp4', 'A file', 'late-ferry.mp4']);
});
