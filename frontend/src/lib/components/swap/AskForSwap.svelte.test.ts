// SPDX-License-Identifier: AGPL-3.0-or-later
/* The question before a guest's request: one file by its name, which files a count stands for, and
 * what the answer says was asked for. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const goto = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto }));

import { api } from '$lib/api/client';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { toasts } from '$lib/shell/toasts.svelte';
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
	expect(said).toContain('Ask the admin to send the file "harbor-walk.mp4" to your own Sift.');
	expect(said).not.toContain('Show which');
});

it('counts several and lists each, one with no name to show as a file', () => {
	const said = ask({ a: 'harbor-walk.mp4', b: null, c: 'late-ferry.mp4' });
	expect(said).toContain('Ask for 3 files in a swap?');
	expect(said).toContain('Ask the admin to send these 3 files to your own Sift.');
	expect(said).toContain('Show which');
	const rows = [...document.querySelectorAll('details li')].map((one) => one.textContent);
	expect(rows).toEqual(['harbor-walk.mp4', 'A file', 'late-ferry.mp4']);
});

it('says what the request is for by name, and leads to that request', async () => {
	const show = vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
	const file = {
		id: 'a',
		kind: 'asset',
		media_type: 'video',
		name: 'harbor-walk.mp4',
		shared: true
	};
	const sent = { id: 'r9', files: { items: [file], total: 1 } };
	const post = vi.spyOn(api, 'post').mockResolvedValue({ ...sent, already_waiting: 0 } as never);
	swapAsk.files(['a'], () => 'harbor-walk.mp4');
	await swapAsk.send();
	const [words, options] = show.mock.calls[0];
	expect(wordsOf(words)).toBe('Request sent for harbor-walk.mp4');
	expect(words).toContainEqual({ text: 'harbor-walk.mp4', kind: 'asset', id: 'a' });
	options?.action?.run();
	expect(goto).toHaveBeenCalledWith('/swap#request-r9');

	post.mockResolvedValue({ ...sent, already_waiting: 2 } as never);
	await swapAsk.send();
	expect(wordsOf(show.mock.calls[1][0])).toBe(
		'Request sent for harbor-walk.mp4. 2 of the things you chose were left out, because those already wait in another request of yours.'
	);
	vi.restoreAllMocks();
});
