import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import DownloadTools from './DownloadTools.svelte';
import { COPY } from './DownloadTools.search';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

it('says a check that failed, and what the next one finds in its place', async () => {
	vi.spyOn(api, 'get').mockResolvedValue({
		tools: [{ key: 'yt-dlp', name: 'yt-dlp', version: '1.0', shipped: true }]
	} as never);
	const post = vi.spyOn(api, 'post').mockRejectedValueOnce(new Error('no answer'));
	drawn = mount(DownloadTools, { target: document.body }) as Record<string, unknown>;
	const check = await until(() =>
		document.querySelector<HTMLButtonElement>(`button[aria-label="${COPY.checkLabel}"]`)
	);
	const said = () => document.querySelector('[role="status"]')?.textContent;

	check.click();
	await until(() => said() === COPY.cannotCheck);

	post.mockResolvedValueOnce({ latest: '2.0', newer: true, problem: null } as never);
	check.click();
	await until(() => said() === COPY.newer('2.0'));
	expect(post).toHaveBeenLastCalledWith('/download-tools/latest', { body: { tool: 'yt-dlp' } });
});
