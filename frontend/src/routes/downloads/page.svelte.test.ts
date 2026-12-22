/* The Downloads screen re-reads its list whenever a download moves. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Page from './+page.svelte';
import { DownloadQueue } from './queue.svelte';
import { downloadChanges } from '$lib/library/changes.svelte';
import { noServerAt } from '../../test-setup';

// What the screen reads beside its list, which this file is not about.
noServerAt(
	'/api/settings',
	'/api/settings/interface',
	'/api/library/folders',
	'/api/tunnels',
	'/api/download-routes',
	'/api/supported-sites',
	'/api/site-connections',
	'/api/downloads/seen',
	'/api/site-options'
);

let host: HTMLElement | undefined;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	vi.restoreAllMocks();
});

describe('a download moving', () => {
	it('reads the list again, once for each move', () => {
		const read = vi.spyOn(DownloadQueue.prototype, 'refresh').mockResolvedValue();
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(Page, { target: host });
		flushSync();
		const opened = read.mock.calls.length;

		downloadChanges.changed();
		flushSync();
		expect(read).toHaveBeenCalledTimes(opened + 1);

		downloadChanges.changed();
		flushSync();
		expect(read).toHaveBeenCalledTimes(opened + 2);
	});
});

describe('another link in the box before the first is answered', () => {
	const FIRST = 'https://www.tiktok.com/@wren';
	const NEXT = 'https://www.tiktok.com/@odo';
	const box = () => host!.querySelector('textarea')!;
	const settle = async () => {
		for (let turn = 0; turn < 8; turn += 1) {
			await Promise.resolve();
			flushSync();
		}
	};
	const paste = (text: string) => {
		box().value = text;
		box().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
	};
	const send = async () => {
		box()
			.closest('form')!
			.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
		await settle();
	};

	function draw(): void {
		vi.spyOn(DownloadQueue.prototype, 'refresh').mockResolvedValue();
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(Page, { target: host });
		flushSync();
	}

	it("does not count the first link's videos over the next, and queues neither", async () => {
		let land!: (found: unknown) => void;
		vi.spyOn(DownloadQueue.prototype, 'preview').mockReturnValue(
			new Promise((yes: (found: unknown) => void) => (land = yes)) as never
		);
		const submit = vi.spyOn(DownloadQueue.prototype, 'submit').mockResolvedValue(null as never);
		draw();
		paste(FIRST);
		await send();
		paste(NEXT);
		land(null);
		await settle();
		expect(submit).not.toHaveBeenCalled();
		expect(box().value).toBe(NEXT);
	});

	it('keeps a link pasted while the first was being queued', async () => {
		let land!: (refusal: unknown) => void;
		vi.spyOn(DownloadQueue.prototype, 'submit').mockReturnValue(
			new Promise((yes: (refusal: unknown) => void) => (land = yes)) as never
		);
		draw();
		paste(`${FIRST}/video/1`);
		await send();
		paste(NEXT);
		land(null);
		await settle();
		expect(box().value).toBe(NEXT);
	});
});
