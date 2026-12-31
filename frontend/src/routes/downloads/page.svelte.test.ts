/* The Downloads screen re-reads its list whenever a download moves. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { goto } from '$app/navigation';
import { page } from '$app/state';
import { api } from '$lib/api/client';
import { session } from '$lib/shell/session.svelte';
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

describe('the list before it has answered', () => {
	const NOTHING = 'Nothing downloading';
	const waiting = () => host!.querySelector('[role="status"][aria-busy="true"]');

	function open(): void {
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(Page, { target: host });
		flushSync();
	}

	it('is drawn as loading, and says nothing is downloading only once it answers empty', async () => {
		let land!: (answer: unknown) => void;
		const real = api.get.bind(api);
		vi.spyOn(api, 'get').mockImplementation(((path: string, options?: never) =>
			path === '/downloads'
				? new Promise((yes) => (land = yes))
				: real(path as never, options)) as never);
		open();
		expect(host!.textContent).not.toContain(NOTHING);
		expect(waiting()).not.toBeNull();
		// Rows on the list's own columns, under the tabs that will stand over them.
		expect(waiting()!.querySelectorAll('li.line').length).toBeGreaterThan(5);
		expect(waiting()!.querySelector('li.line')!.querySelectorAll('.cell').length).toBeGreaterThan(
			2
		);
		expect(host!.querySelector('.narrowing')).not.toBeNull();

		land({ downloads: [], total: 0, matched: 0, counts: {}, summary: null });
		await vi.waitFor(() => {
			flushSync();
			expect(host!.textContent).toContain(NOTHING);
		});
		expect(host!.textContent).not.toContain('Works with');
		expect(host!.querySelector('.narrowing')).toBeNull();
		expect(waiting()).toBeNull();
	});

	it('keeps the tabs and the search as tall as they last stood while the list is read', () => {
		// On a phone the tabs take a second line once their counts are in.
		localStorage.setItem('sift.room.downloads.narrowing', `136,${window.innerWidth}`);
		const real = api.get.bind(api);
		vi.spyOn(api, 'get').mockImplementation(((path: string, options?: never) =>
			path === '/downloads' ? new Promise(() => {}) : real(path as never, options)) as never);
		open();
		const strip = host!.querySelector<HTMLElement>('.narrowing');
		expect(strip?.parentElement?.style.blockSize).toBe('136px');
		localStorage.removeItem('sift.room.downloads.narrowing');
	});

	it('says only what went wrong when it could not be read', async () => {
		const real = api.get.bind(api);
		vi.spyOn(api, 'get').mockImplementation(((path: string, options?: never) =>
			path === '/downloads'
				? Promise.reject(new Error('gone'))
				: real(path as never, options)) as never);
		open();
		await vi.waitFor(() => {
			flushSync();
			expect(host!.querySelector('[role="alert"]')).not.toBeNull();
		});
		expect(host!.textContent).not.toContain(NOTHING);
		expect(waiting()).toBeNull();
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

describe('a link shared from another app', () => {
	const LINK = 'https://www.tiktok.com/@wren/video/1';
	const box = () => host!.querySelector('textarea')!.value;

	function arrive(role: 'admin' | 'guest', query: Record<string, string>) {
		session.viewer = { id: 'u1', role } as typeof session.viewer;
		page.url = new URL(`http://localhost/downloads?${new URLSearchParams(query)}`);
		vi.spyOn(DownloadQueue.prototype, 'refresh').mockResolvedValue();
		vi.spyOn(DownloadQueue.prototype, 'narrow').mockResolvedValue(undefined as never);
		const submit = vi.spyOn(DownloadQueue.prototype, 'submit').mockResolvedValue(null as never);
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(Page, { target: host });
		flushSync();
		return submit;
	}

	afterEach(() => {
		session.viewer = undefined;
		page.url = new URL('http://localhost/');
		vi.mocked(goto).mockClear();
	});

	it('is put in the box and off the address, and is not started', () => {
		const submit = arrive('admin', { title: 'A clip', text: `Look: ${LINK}`, show: 'failed' });
		expect(box()).toBe(LINK);
		expect(submit).not.toHaveBeenCalled();
		expect(goto).toHaveBeenCalledExactlyOnceWith(
			'/downloads?show=failed',
			expect.objectContaining({ replace: true })
		);
	});

	it('is taken off the address even where it held no link', () => {
		arrive('admin', { text: 'remind me about the camera' });
		expect(box()).toBe('');
		expect(goto).toHaveBeenCalledExactlyOnceWith('/downloads', expect.anything());
	});

	it('changes nothing for a guest', () => {
		arrive('guest', { url: LINK });
		expect(box()).toBe('');
		expect(goto).not.toHaveBeenCalled();
	});
});
